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
import logging

from GaussMaster.global_vars import LANGUAGE
from GaussMaster.llms.executor import llm_call
from GaussMaster.multiagents.agent_core.base.action import Action
from GaussMaster.multiagents.agent_core.base.memory.message import CollaborateMessage
from GaussMaster.multiagents.agent_core.prompts.reason_type import ReasonType
from GaussMaster.multiagents.agent_core.prompts.reporter_prompt import reporter_desc_prompt, SYSTEM_PROMPT_ROOT_CAUSE, \
    SYSTEM_PROMPT_SOLUTION, AUTO_PROMPT
from GaussMaster.multiagents.agent_core.utils.utils import extract_prompt_context


class SummaryRootCause(Action):
    name: str = "SummaryRootCause"
    echo_back: str = "reporter生成报告中..."
    mark: str = "REPORTER_GENERATED"

    async def route_alert_type(self, goal):
        prompt_type_desc = "\n".join([f"{tt.reason_name}: {tt.value.desc}" for tt in ReasonType])
        rsp = await llm_call(AUTO_PROMPT.format(prompt_type=prompt_type_desc,
                                                question=goal), self.llm)
        rsp = str(rsp).strip()
        rsp = rsp.strip()
        if rsp not in [item.reason_name for item in ReasonType]:
            rsp = ReasonType.GENERAL_TASK.value.name
        logging.debug("The prompt template type that matches: %s", rsp)
        return rsp

    async def run(self, message: CollaborateMessage, **kwargs):
        process_str = message.content[0]
        goal = kwargs.get("goal")
        summary = kwargs.get("summary", [])

        alert_type = await self.route_alert_type(goal)

        if len(summary) >= 2 and isinstance(summary[1], dict):
            # Reusing summaries when there is only one expert
            root_cause = summary[1].get("content", "")
            content = []
            extract_prompt_context(summary, content)
            process_str = "\n".join(content)
        else:
            # Reasoning Root Cause Summary
            root_cause_desc = reporter_desc_prompt.get(LANGUAGE).format(
                question=goal,
                process_str=process_str,
                instruction=ReasonType.get_reason_type(alert_type).multi_agent.get('root_cause'),
                output_name='根因总结'
            )

            root_cause = await llm_call(root_cause_desc, self.llm, SYSTEM_PROMPT_ROOT_CAUSE)

        # output solution
        solution_desc = reporter_desc_prompt.get(LANGUAGE).format(
            question=goal,
            process_str=process_str,
            instruction=ReasonType.get_reason_type(alert_type).guidance.get('solution'),
            output_name='解决方案'
        )
        solution = await llm_call(solution_desc, self.llm, SYSTEM_PROMPT_SOLUTION)
        msg = CollaborateMessage(
            content=[root_cause, solution]
        )
        return msg