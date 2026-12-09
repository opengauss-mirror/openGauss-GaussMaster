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
import time
from typing import Optional, Any, List

from pydantic import BaseModel, ConfigDict, Field

from GaussMaster.constants import MESSAGE_SEND_TO_ALL
from GaussMaster.multiagents.agent_core.agents.actions.user_requirement import UserRequirement
from GaussMaster.multiagents.agent_core.base.base_agent import BaseAgent
from GaussMaster.multiagents.agent_core.base.base_env import Environment
from GaussMaster.multiagents.agent_core.base.memory.message import CollaborateMessage
from GaussMaster.utils.ui_output_util import DONE_FLAG


class Team(BaseModel):
    """Build an agent team and realize agent collaboration"""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    env: Optional[Environment] = None
    idea: str = Field(default="")

    def __init__(self, **data: Any):
        super(Team, self).__init__(**data)

    @property
    def back_queue(self):
        return self.env.back_queue

    def hire(self, roles: List[BaseAgent]):
        """Hire roles for team"""
        self.env.add_roles(roles)

    def run_project(self, message, send_to: str = ""):
        """Publish a message to start the project"""

        # Publish user requirement by default.
        self.env.publish_message(
            CollaborateMessage(content=[message], cause_by=UserRequirement.get_class_name(),
                               send_to={send_to} if send_to else {MESSAGE_SEND_TO_ALL},
                               send_from='user',
                               created_at=int(time.time() * 1000))
        )

    async def run(self, n_round=3, with_message=None, send_to=""):
        """Run according to predefined SOP process"""
        if with_message:
            self.run_project(with_message, send_to)

        while n_round > 0:
            n_round -= 1
            await self.env.run()

            logging.info(f"max n_round={n_round!r} left.")

        await self.env.back_queue.put([DONE_FLAG])

        return self.env.history