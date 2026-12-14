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
from abc import ABC, abstractmethod
from typing import List, Any, Iterable

from pydantic import Field, BaseModel, ConfigDict

from GaussMaster.multiagents.agent_core.base.memory.message import Message


class Memory(BaseModel, ABC):
    """base class for short-term memory"""
    unstored_index: int = Field(default=0)

    model_config = ConfigDict(arbitrary_types_allowed=True)

    @abstractmethod
    def filter_memory(self):
        pass

    def update_unstored_index(self):
        self.unstored_index += 1

    def reset_unstored_index(self):
        self.unstored_index = 0

    @property
    @abstractmethod
    def history(self) -> List[Message]:
        pass

    @abstractmethod
    async def add_message(self, message, history_len) -> None:
        pass

    async def add_batch(self, messages: Iterable[Message]):
        for message in messages:
            await self.add_message(message, 0)


class AgentMemory(Memory):
    """Agent Memory"""
    session_id: str = Field(default='')
    messages: List[Message] = Field(default=[])
    storage_engine: Any = Field(default=None)

    def __init__(self, **data: Any):
        super().__init__(**data)

    async def add_message(self, message: Message, history_len=0):
        """Add one message to list"""
        self.messages.append(message)

    @property
    def history(self) -> List[Message]:
        """Get history Messages"""
        # return a copy to avoid modification
        return self.messages[:]

    def get_messages_content(self, k=0) -> str:
        """Obtain a string of the specified length for the message"""
        return "\n".join([str(m) for m in self.messages[-k:]])

    def get_by_actions(self, action):
        pass

    def save_memory(self):
        pass

    def filter_memory(self):
        pass

    def clear(self):
        """
        clear memory contents.
        """
        self.messages = []