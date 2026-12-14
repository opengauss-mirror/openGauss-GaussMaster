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
from GaussMaster.global_vars import LANGUAGE
from GaussMaster.llms.executor import llm_call
from GaussMaster.multiagents.agent_core.base.action import Action
from GaussMaster.multiagents.agent_core.base.memory.message import CollaborateMessage
from GaussMaster.multiagents.agent_core.prompts.reason_type import ReasonType
from GaussMaster.multiagents.agent_core.prompts.reporter_prompt import AUTO_PROMPT, reporter_desc_prompt, \
    SYSTEM_PROMPT_ROOT_CAUSE
from GaussMaster.multiagents.agent_core.utils.exception_helper import retry_with_condition
from GaussMaster.multiagents.agent_core.utils.utils import extract_prompt_context

ROOT_CAUSE_PROMPT = """## 故障现象
{question}

## 诊断历史
{context}

## 你的任务
诊断历史记录了导致该故障现象的多个可能原因的任务分析过程，请根据这些分析过程推断出导致该故障的最终原因与判断依据，不要给出建议。
最终原因里请务必先列出那些确认有异常任务作为故障原因的概括。
若诊断内容无异常提示或无法判断原因，则如实给出总结判断即可，不要编造异常，也不要给出建议。
"""


class AgentSummarize(Action):
    """
    agent self-summary
    """
    name: str = "AgentSummarize"
    goal: str = "根据诊断内容上下文，生成故障的最终根因总结"
    echo_back: str = "自总结中..."
    mark: str = "SUMMARY"

    def get_mark(self, role):
        """Get the echo identification"""
        name = role.name
        if ' ' in name:
            return name.replace(' ', '_').upper() + '_' + self.mark
        return name.upper() + '_' + self.mark

    @retry_with_condition()
    async def reasoning(self, user_prompt, system_prompt="") -> str:
        """Call llm"""
        rsp = await llm_call(user_prompt, self.llm, system_prompt)

        return rsp

    async def dispatcher_summarize(self, role):
        """Dispatcher's inherent summary mode"""
        # Select the matching root cause prompt
        prompt_type_desc = "\n".join([f"{tt.reason_name}: {tt.value.desc}" for tt in ReasonType])
        rsp = await llm_call(AUTO_PROMPT.format(prompt_type=prompt_type_desc,
                                                question=role.anomaly_name), self.llm)
        rsp = rsp.strip()
        if rsp not in [item.reason_name for item in ReasonType]:
            rsp = ReasonType.GENERAL_TASK.value.name
        # Format template
        context = []
        extract_prompt_context(role.diag_process, context)
        reporter_desc = reporter_desc_prompt.get(LANGUAGE, reporter_desc_prompt["zh"])
        root_cause_desc = reporter_desc.format(
            question=role.anomaly_name,
            process_str="\n".join(context),
            instruction=ReasonType.get_reason_type(rsp).guidance.get('root_cause'),
            output_name='根因总结'
        )
        # Start reasoning
        rsp = await llm_call(root_cause_desc, self.llm, SYSTEM_PROMPT_ROOT_CAUSE)
        return rsp

    async def run(self, role):
        if role.name == 'dispatcher':
            rsp = await self.dispatcher_summarize(role)
        else:
            sys_prompt = "你是一个根因文案分析助手，可以从诊断过程中分析出真正导致故障的原因"
            # Extract the role report content to generate prompt
            report = role.get_diagnosis_report()
            context = []
            extract_prompt_context(report, context)
            user_prompt = ROOT_CAUSE_PROMPT.format(question=role.goal,
                                                   context="\n".join(context))
            rsp = await self.reasoning(user_prompt, sys_prompt)

        msg = CollaborateMessage(
            content=[role.goal, rsp],
            role=role.get_setting(),
            send_from=role.name,
            cause_by=AgentSummarize.get_class_name(),
            send_to={'reporter'}
        )

        return msg