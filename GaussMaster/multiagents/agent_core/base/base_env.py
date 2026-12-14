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
import logging
from asyncio import Queue
from typing import Any, Dict, Iterable, TYPE_CHECKING

from pydantic import Field, BaseModel, ConfigDict

from GaussMaster.constants import MESSAGE_SEND_TO_ALL
from GaussMaster.multiagents.agent_core.base.memory.message import Message

# Avoid circular imports
if TYPE_CHECKING:
    from GaussMaster.multiagents.agent_core.base.base_agent import BaseAgent


class Environment(BaseModel):
    """
    Environment, which includes roles, the roles to publish and subscribe to messages through the environment.
    """
    model_config = ConfigDict(arbitrary_types_allowed=True)

    desc: str = Field(default="")
    roles: Dict[str, "BaseAgent"] = Field(default_factory=dict, validate_default=True)
    role_addrs: Dict[str, "BaseAgent"] = Field(default_factory=dict, exclude=True)
    history: str = ""
    back_queue: Queue = Field(default=None)  # Front-end echo

    def __init__(self, **data: Any):

        super().__init__(**data)
        if not self.back_queue:
            self.back_queue = asyncio.Queue()

    def add_roles(self, roles: Iterable["BaseAgent"]):
        """Add some roles to the environment"""
        for role in roles:
            self.roles[role.name] = role

        for role in roles:  # Initialize environment information for each character
            role.set_env(self)

    def publish_message(self, message: Message) -> bool:
        """Publish a message to a specified role"""
        found = False

        def is_found(msg: "Message", name: str):
            """Determine whether the recipient of the message is correct"""
            if MESSAGE_SEND_TO_ALL in msg.send_to:
                return True

            if name in msg.send_to:
                return True
            return False

        for role_name, role in self.role_addrs.items():
            if is_found(message, role_name):
                role.push_message(message)
                found = True
        if not found:
            logging.warning(f"Message no recipients: {message.dump()}")
        self.history += f"\n{message}"

        return True

    async def run(self):
        """Start all roles running"""
        futures = []
        for agent in self.roles.values():
            future = agent.run()
            futures.append(future)

        await asyncio.gather(*futures, return_exceptions=True)

    def set_addresses(self, obj, role_name):
        """Set the addresses of the object"""
        self.role_addrs[role_name] = obj