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
from typing import List, TYPE_CHECKING

from pydantic import ConfigDict, model_validator

from GaussMaster.multiagents.agent_core.agents.actions.experience_retrieval import ExperienceRetrieval
from GaussMaster.multiagents.agent_core.agents.actions.hand_over import HandOver
from GaussMaster.multiagents.agent_core.agents.actions.recruit_agents import RecruitAgents
from GaussMaster.multiagents.agent_core.agents.actions.subgoal_decomposition import SubgoalDecomposition
from GaussMaster.multiagents.agent_core.agents.actions.user_requirement import UserRequirement
from GaussMaster.multiagents.agent_core.base.base_agent import BaseAgent
from GaussMaster.multiagents.agent_core.base.memory.message import CollaborateMessage
from GaussMaster.multiagents.config.dbmind_config import DBMIND_DETECTIONS
from GaussMaster.multiagents.agent_core.utils.exception_helper import stream_exception_catcher
from GaussMaster.multiagents.agent_core.utils.output_parse_util import AgentFinish
from GaussMaster.multiagents.config.dbmind_config import alarm_to_inspection_key
from GaussMaster.utils.ui_output_util import formatter_progress, \
    formatter_title

if TYPE_CHECKING:
    from GaussMaster.multiagents.agent_core.environment.dba_env import DBAEnvironment


class DBA(BaseAgent):
    """
    This agent is used to diagnose the root cause of database failure problems asked by users,
    and the workflow is mainly root cause planning and team recruitment
    """

    name: str = "DBA"
    desc: str = "你是一名DBA，你负责数据库系统发生故障后分析故障，对故障进行子任务分解，最后招募专家团队解决故障并恢复"
    anomaly_name: str = ""
    alarm: dict = None  # alarm info

    model_config = ConfigDict(extra="allow")

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._action_router({UserRequirement: [SubgoalDecomposition, ExperienceRetrieval, RecruitAgents]})
        self._set_react_mode(react_mode="by_order")

    @model_validator(mode='before')
    @classmethod
    def private_attr_setting(cls, values):
        """Adapt private business logic in advance"""
        values["goal"] = values.pop("query")
        try:
            values["alarm"] = json.loads(values["goal"])
        except json.JSONDecodeError as e:
            raise ValueError(f"Incorrect value for parameter query, JSON parsing failed.") from e
        if not values["alarm"].get('metric_name'):
            raise ValueError(f"Incorrect value for parameter query, field metric_name is missing")
        metric = values["alarm"]['metric_name']
        # metric maybe contain multi metrics,eg:user_violation_attack,scanning_attack
        metric = metric.split(',', 1)[0]
        anomaly_config = DBMIND_DETECTIONS.get(alarm_to_inspection_key(values["alarm"]))
        if not anomaly_config:
            raise ValueError(f"This alarm item is not currently supported:{metric}")
        values["anomaly_name"] = anomaly_config['anomaly_name']
        return values

    def set_env(self, env: "DBAEnvironment"):
        """Set up the environment in which the agent works."""
        self.ac.env = env
        if env:
            env.set_addresses(self, self.addresses)
        else:
            raise TypeError

    async def _act(self) -> CollaborateMessage:
        # Set echo
        if self.ac.todo.echo_back:
            await self.back_queue.put([formatter_progress(self.ac.todo.echo_back, self.ac.todo.get_mark(self))])

        logging.info(f"{self.name}: to do {self.ac.todo}({self.ac.todo.goal})")
        # Execute action
        response = await self.ac.todo.run(self.ac.history, goal=self.anomaly_name, roles=self.ac.env.group)

        step_title = formatter_title(str(self.ac.state + 1) + ". " + self.ac.todo.goal, 4)
        await self.ac.memory.add_message(CollaborateMessage(content=[step_title, ""]))

        if isinstance(response, AgentFinish):
            msg = CollaborateMessage(
                content=[response.log, response.return_values],
                role=self._setting,
                cause_by=self.ac.todo.get_class_name(),
                send_from=self.name
            )
        else:  # AgentExcept
            raise TypeError(f"{self.ac.todo} output format exception:{response}")
        await self.ac.memory.add_message(msg)
        return msg

    @stream_exception_catcher
    async def run(self, with_message=None):
        """Observe, and think and act based on the results of the observation"""

        if not await self._observe():
            # If there is no new information, suspend and wait
            logging.info(f"{self.name}: no news. waiting.")
            return

        # 除CPU场景其他不支持多智能体协作，设置Handover直接交由专家dispatcher处理
        if self.alarm['metric_name'] not in DBMIND_DETECTIONS["os_cpu_user_usage"]["related_metrics"]:
            self.set_actions([HandOver])

        rsp = await self.react()

        # Reset the next action to be taken.
        self.set_todo(None)

        recruit_res = rsp.content[-1]
        if not isinstance(recruit_res, dict):
            raise ValueError(f"No expert assignment information was matched: {rsp.content}")

        # init expert group
        experts_name = list(recruit_res.keys())
        self.init_experts(experts_name=experts_name)
        rsp.send_to = experts_name + ["reporter"]

        # Scenarios that multi-agent collaboration is not currently supported
        if self.alarm['metric_name'] not in DBMIND_DETECTIONS["os_cpu_user_usage"]["related_metrics"]:
            self.publish_message(rsp)
            return rsp

        # Format the DBA diagnostic process and send it to the reporter
        record = self.format_report(self.ac.history)
        rsp.content[0] = record
        self.publish_message(rsp)

        return rsp

    @staticmethod
    def format_report(record: List) -> List:
        """Format each message output as a report"""
        res = []
        for m in record:
            # Filter user requests
            if len(m.content) < 2:
                continue
            if isinstance(m.content[0], str):
                res.append(json.loads(m.content[0]))
            else:
                res.append(m.content[0])

        return res

    def init_experts(self, experts_name=None):
        """recruit experts"""
        roles = []
        experts_name = experts_name if experts_name else list(self.ac.env.group.keys())
        for name in experts_name:
            role_object = self.ac.env.group.get(name)
            # Note that each agent must reinitialize its own model object
            # to avoid data overwriting during asynchronous concurrency
            r = role_object(llm=self.llm, goal=self.goal)
            r.init_memory()
            roles.append(r)
        self.ac.env.add_roles(roles)
        logging.debug("The expert team recruited by %s is: %s", self.name, experts_name)