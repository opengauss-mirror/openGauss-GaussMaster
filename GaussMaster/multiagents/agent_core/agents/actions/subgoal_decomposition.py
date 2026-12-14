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
from typing import List

from GaussMaster.llms.executor import llm_call
from GaussMaster.multiagents.agent_core.base.action import Action

from GaussMaster.multiagents.agent_core.rag.rag import QARetrieve, OPSKnowledgeRetrieve
from GaussMaster.multiagents.agent_core.tools import pipeline_tools
from GaussMaster.multiagents.agent_core.utils.exception_helper import retry_with_condition
from GaussMaster.multiagents.agent_core.utils.output_parse_util import AgentFinish, output_parser

from GaussMaster.utils.ui_output_util import formatter_table

COT_SAMPLE_NUM = 3

SYSTEM_PROMPT_ZH = """
你是一个工具识别助手，擅长根据给定的原因匹配对应的工具名称

## 根因诊断工具说明及工具名称
{tools}
"""

USER_PROMPT_ZH = """
## 输出格式，要求采用json格式
{{  
    "thought": //// 根据你的目标和注意事项输出你的推理，你应该怎么做
    "action": "Final Answer",
    "action_input": {{"你推理的根因1":"","你推理的根因2":"匹配的工具名称"}} //// 输出推理后的最终根因和匹配的工具名称的集合，注意若根因有对应的工具则输出对应的工具名称，没有则为空，不要刻意匹配工具
}}

## 注意事项
1. 先参考上下文生成精简的根因集合
2. 从已支持的根因诊断工具中识别出针对##目标##的其他可能的根因
3. 根据你的经验生成除了上述你认为还有可能的其他根因
4. 最后将前3步生成的所有根因进行整合过滤，若根因有匹配的工具，则输出对应工具名称，如##"长事务":"get_long_transaction_status"##，注意不要输出与目标关系不大的根因

现在你需要根据##你的目标##，务必参考##注意事项##一步步思考，严格按照##输出格式##输出最后的根因集合
"""

PLAN_FUSION_ZH = """
## 故障说明
{question}

## 上下文
{context}

## 你的任务
请你对上下文中提供的原因集合去重，使得含义相同的原因只留一个，原因间有重叠关系也算为重复，但不要考虑因果关系等进行去重
若上下文中没有提供任何原因，则根据故障说明推理出你认为导致数据库系统出现该故障的可能原因
对于给定的原因不许修改原名称

输出格式要求采用json格式：
{{  
    "thought": string, //// 你的推理
    "action": "Final Answer",
    "action_input": ["原因1", "原因2"]
}}

"""

TOOL_MATCH_ZH = """
## 原因列表
{reasons}

## 输出格式
{{  
    "thought": string, //// 你的推理
    "action": "Final Answer",
    "action_input": {{"原因1":"匹配的工具名称1", "原因2":"匹配的工具名称2",...}}
}}

## 你的任务
为原因列表中每个原因识别出诊断该原因的唯一工具
当你分析某些原因间含义重复，则删除重复的原因，非重复原因不可丢失
若原因无匹配的合适工具，则值为空，不要捏造工具
只给出最终json格式的答案！不要包含任何其他文本或说明
"""

EXTRACT_REASON_ZH = """
## 用户问题
{question}

## 上下文
{context}

## 输出格式，要求采用json格式
{{  
    "action": "Final Answer",
    "action_input": ["原因1", "原因2"] 
}}

## 示例
例如内容为索引缺失导致慢sql使用了全表扫描，进一步加剧CPU使用率，则其原因可提炼为索引缺失即可，不要加多余文字描述原因外的内容

现在你需要一步步思考从上下文中总结出用户问题对应的原因，原因必须精简，不需要体现因果等关系
你要判断上下文里内容是否在分析用户问题故障现象的原因，若不是，则不需要提取原因，将action_input设置为空列表即可
"""


class SubgoalDecomposition(Action):
    """
    生成告警可能的根因集合
    """
    name: str = "SubgoalDecomposition"
    goal: str = "检索运维知识库，识别异常发生的可能原因"
    echo_back: str = "DBA分析故障中..."
    mark: str = "ANALYSIS"

    @retry_with_condition(condition=AgentFinish)
    async def reasoning(self, user_prompt, system_prompt="") -> AgentFinish:
        """Call LLM"""
        rsp = await llm_call(user_prompt, self.llm, system_prompt)

        output = output_parser.parse_action(rsp)

        return output

    async def retrieve_by_rag(self, question, cot_samples) -> List[tuple]:
        """Retrieve QA kb"""
        retrieve_engine = QARetrieve()
        score, chunk = await retrieve_engine.search(question, cot_samples, cot_samples, cot_samples)
        if not score:
            return []

        # Collect related chunks
        res = []
        tasks = {}
        for index, answer in enumerate(chunk):
            # Scores are difficult to define and can only be determined through experience
            if score[index] < -15:
                continue
            title = answer[retrieve_engine.text_field.index('title')]
            task = asyncio.create_task(self.reasoning(
                EXTRACT_REASON_ZH.format(question=question, context=answer[retrieve_engine.text_field.index('text')]),
                "你是一个文字分析助手，能够从给定片段中提炼出用户想要的信息")
            )
            tasks.update({task: title})
        rsp = await asyncio.gather(*tasks.keys())

        # Associating results with source documents
        for source, reasons in zip(tasks.values(), rsp):
            if reasons.return_values:
                res.append((reasons.return_values, source))

        return res

    async def run(self, *args, **kwargs) -> AgentFinish:
        """ Use multiple search methods to generate multiple root cause sets
            output: AgentFinish({"原因1": tool1, ...}, {"type":"table", "content":{"header":xx, "rows":xx}})
        """
        cot_samples = kwargs.get("cot_sample_num") or COT_SAMPLE_NUM
        goal = kwargs.get("goal") if kwargs.get("goal") else self.goal

        # 1. Retrieve the reason from the ops knowledge base,
        chunks = await OPSKnowledgeRetrieve().search(goal, cot_samples, cot_samples, cot_samples, reason=True)
        k = [e for c in chunks for e in c.reasons]
        logging.debug(f"Retrieved operation and maintenance knowledge fragments: %s", k)

        # 2. If no valid information is found, use RAG to further search for possible reasons
        rag_res = []
        if not k:
            logging.warning("No matching documents found in the ops knowledge base,"
                            " the QA knowledge base will be used for retrieval.")
            rag_res = await self.retrieve_by_rag(goal + "的原因或根因", cot_samples)

            for r in rag_res:
                k.extend(r[0])
            logging.debug("The set of reasons retrieved by RAG is: %s", k)

        if not k:
            raise Exception("No possible root cause was found")
        # 3. Match pipeline tools

        rsp = await self.reasoning(TOOL_MATCH_ZH.format(reasons='\n'.join(k)),
                                   SYSTEM_PROMPT_ZH.format(tools=pipeline_tools.desc))
        res = rsp.return_values

        # Fill in the missing reasons for the returned results
        if isinstance(res, dict):
            for r in k:
                if r not in res:
                    res.update({r: ""})
        else:
            res = dict(zip(k, ["" for _ in range(len(k))]))
        logging.debug("The mapping relationship between tasks and tools is: %s", res)

        # Format output content
        header = ["原因", "来源文档"]
        # The user document name to be adapted later will be used as the source document
        data = [(";".join(c.reasons), "基础运维知识库") for c in chunks]
        data.extend((",".join(tup[0]), tup[1]) for tup in rag_res)
        return AgentFinish(res, json.dumps(formatter_table(header, data), ensure_ascii=False))