# Copyright (c) 2026 Huawei Technologies Co.,Ltd.
#
# openGauss is licensed under Mulan PSL v2.
# You can use this software according to the terms and conditions of the Mulan PSL v2.
# You may obtain a copy of Mulan PSL v2 at:
#
#          http://license.coscl.org.cn/MulanPSL2
#
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND,
# EITHER EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT,
# MERCHANTABILITY OR FIT FOR A PARTICULAR PURPOSE.
# See the Mulan PSL v2 for more details.
import asyncio
import json
import logging
from typing import NamedTuple, List, Dict

from GaussMaster.llms import instantiate_llm
from GaussMaster.llms.executor import llm_call
from GaussMaster.multiagents.agent_core.agents.actions.experience_retrieval import ExperienceRetrieval
from GaussMaster.multiagents.agent_core.agents.actions.subgoal_decomposition import SubgoalDecomposition
from GaussMaster.multiagents.agent_core.base.action import Action
from GaussMaster.multiagents.agent_core.base.memory.message import CollaborateMessage
from GaussMaster.multiagents.agent_core.utils.exception_helper import retry_with_condition
from GaussMaster.multiagents.agent_core.utils.output_parse_util import AgentFinish, output_parser

from GaussMaster.utils.ui_output_util import formatter_table

CHUNK_SIZE = 4  # Experience points
SYSTEM_PROMPT_ZH = """
你是一名DBA，可以根据要求为给定原因集合中的每个原因匹配合适的专家进行诊断

## 专家集合
{agents}
"""


USER_PROMPT = """
## 原因集合: 
{rc_set}

## 输出json格式
{{
    "action": "Final Answer", // 该值为固定值
    "action_input": {{专家1:[原因1, 原因2], 专家2:[原因1]}}  // 原始原因名称不要变更
}}

请为每个专家分配合适的原因列表并输出，每个原因只能分配给一个专家
原因集合中的原因都要被分配，不能丢失
直接给出最终json格式的答案，不能包含任何其他文本或说明！
"""

UPDATE_REASONS_PROMPT = """
【任务描述】
请执行“模糊去重”操作：从【原因列表1】中，移除所有与【原因列表2】中任何原因在语义上高度相关或文本内容高度重叠的项目。

【处理原则】
语义相关性优先：不仅检查字面完全匹配，更要理解原因的核心含义。如果两个原因表达的是同一个问题，即使文字有差异，也应视为重复（例如慢sql与耗时较高的SQL）。
包含关系即重复：如果【原因列表1】中的某个原因是【原因列表2】中某个原因的组成部分（例如：“连接数激增” vs “业务压力增大与连接数激增”），则认为它们高度相似，需要去重。
完全匹配必去重：字面完全相同的项必须被移除。

【输入数据】
原因列表1: {reasons}

原因列表2: {experience}

【输出格式要求】
```json
{{
    "action": "Final Answer", //该值为固定值
    "action_input": [原因1, 原因2, ...] // 原始原因名称不要变更
}}
```

"""


def merge_dicts(*dicts) -> Dict:
    """Merge all dictionaries"""
    keys = set().union(*dicts)
    merged = {}
    for k in keys:
        value = []
        for d in dicts:
            if k not in d:
                continue
            v = d[k]
            value.extend(v if isinstance(v, list) else [v])
        merged[k] = value
    return merged


class RecruitAgents(Action):
    name: str = "RecruitAgents"
    goal: str = "招募专家，分配诊断任务"
    echo_back: str = "DBA招募专家中..."
    mark: str = "RECRUIT_AGENT"

    @retry_with_condition(condition=AgentFinish)
    async def reasoning(self, user_prompt, sys_prompt=''):
        """Model reasoning"""
        # When dealing with asynchronous concurrency,
        # avoid using a single instance of the model to prevent result overwriting.
        rsp = await llm_call(user_prompt, instantiate_llm(self.llm), sys_prompt)

        output = output_parser.parse_action(rsp)
        return output

    async def process_chunk(self, agents: str, reasons: List) -> Dict:
        """Constructing prompt"""
        sys_prompt = SYSTEM_PROMPT_ZH.format(**{'agents': agents})
        user_prompt = USER_PROMPT.format(**{'rc_set': reasons})
        res = await self.reasoning(user_prompt, sys_prompt)
        return res.return_values

    async def run(self, *args, **kwargs) -> NamedTuple:
        """
        Based on the list of reasons, recruit matching experts
        """
        messages: List[CollaborateMessage] = args[0]
        if len(messages) < 2:
            raise ValueError(f"Action({self.name}): Wrong number of messages")

        experience, path = [], {}
        for m in messages:
            if m.cause_by == ExperienceRetrieval.get_class_name():
                experience = m.content[-1]
            if m.cause_by == SubgoalDecomposition.get_class_name():
                path = m.content[-1]

        if not kwargs.get("roles"):
            raise ValueError(f"Action({self.name}): Failed to obtain the information of the agent role")

        agents = "\n".join([name + ": " + obj.description() for name, obj in kwargs.get("roles").items() if name != 'dispatcher'])
        # Remove duplicate reasons
        rsp = await self.reasoning(UPDATE_REASONS_PROMPT.format(reasons=list(path.keys()), experience=experience))
        reasons = rsp.return_values
        chunks = [reasons[i:i + CHUNK_SIZE] for i in range(0, len(reasons), CHUNK_SIZE)]
        # Conduct parallel reasoning on the reasons in multiple chunks, and then aggregate them.
        # This approach helps to avoid poor model generation quality caused by an excessive number of reasons.
        tasks = [asyncio.create_task(self.process_chunk(agents, chunk)) for chunk in chunks]
        results = await asyncio.gather(*tasks)
        res_dict = merge_dicts(*results)

        def generate_res(res, empiric) -> AgentFinish:
            # Add the matching tool for the reasons.
            new_res = {}
            for k, v in res.items():
                n_v = {}
                for rc in v:
                    n_v[rc] = path.get(rc)
                new_res[k] = n_v
            # Adaptation report output format
            new_res = {k: v for k, v in new_res.items() if v not in ["", [], {}, ()]}
            # add dispatcher
            new_res.update({'dispatcher': dict.fromkeys(empiric, '')})
            header = list(new_res.keys())
            data = [";".join(list(e.keys())) for e in new_res.values()]
            res = AgentFinish(new_res, json.dumps(formatter_table(header, [tuple(data)]), ensure_ascii=False))
            logging.debug(f"The final reason-matching result is: %s", new_res)
            return res
        return generate_res(res_dict, experience)