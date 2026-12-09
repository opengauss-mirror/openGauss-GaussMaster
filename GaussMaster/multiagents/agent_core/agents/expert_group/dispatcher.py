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
import json
import logging

from pydantic import ConfigDict

from GaussMaster.multiagents.agent_core.agents.actions.agent_summarize import AgentSummarize
from GaussMaster.multiagents.agent_core.agents.actions.hand_over import HandOver
from GaussMaster.multiagents.agent_core.agents.actions.recruit_agents import RecruitAgents
from GaussMaster.multiagents.agent_core.agents.actions.scheduled import Scheduled
from GaussMaster.multiagents.agent_core.base.base_agent import BaseAgent
from GaussMaster.multiagents.agent_core.base.memory.message import CollaborateMessage
from GaussMaster.multiagents.config.dbmind_config import DBMIND_DETECTIONS, alarm_to_inspection_key
from GaussMaster.utils.ui_output_util import formatter_progress, formatter_str, formatter_title


class Dispatcher(BaseAgent):
    name: str = "dispatcher"
    anomaly_name: str = ""
    desc: str = "你是一个调度员，可以检索已有诊断经验并直接调度执行"

    model_config = ConfigDict(extra="allow")

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        try:
            alarm = json.loads(self.goal)
        except json.JSONDecodeError as e:
            raise ValueError(f"Incorrect value for parameter query, JSON parsing failed.") from e
        if not alarm.get('metric_name'):
            raise ValueError(f"Incorrect value for parameter query, field metric_name is missing")
        metric_name = alarm['metric_name']
        # metric maybe contain multi metrics,eg:user_violation_attack,scanning_attack
        metric_name = metric_name.split(',', 1)[0]
        detection = DBMIND_DETECTIONS.get(alarm_to_inspection_key(alarm))
        if not detection:
            raise ValueError(f"This alarm item is not currently supported:{metric_name}")
        self.anomaly_name = detection["anomaly_name"]

        self._action_router({HandOver: [Scheduled, AgentSummarize],
                             RecruitAgents: [Scheduled, AgentSummarize]})
        self._set_react_mode(react_mode="by_order")

    async def _act(self) -> CollaborateMessage:
        """action"""
        if self.ac.todo.echo_back:
            mark = self.ac.todo.get_mark(self)
            await self.back_queue.put([formatter_progress(self.name + self.ac.todo.echo_back, mark)])

        logging.info(f"{self.name}: to do {self.ac.todo}({self.ac.todo.goal})")
        # Execute action
        rsp = await self.ac.todo.run(self)

        # Generate the expert's front-end content to the reporter
        if isinstance(self.ac.todo, AgentSummarize):
            # Get the diagnostic process of the previous action
            report = json.loads(self.ac.memory.history[-1].content[-1])
            report.insert(0, formatter_str(rsp.content[-1]))
            report.insert(0, formatter_title("自总结", 3))
            rsp.content[-1] = report

        await self.ac.memory.add_message(rsp)
        return rsp