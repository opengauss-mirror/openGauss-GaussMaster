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
import time
from asyncio import Queue, QueueEmpty
from typing import List, Union, Set, Optional

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

from GaussMaster.constants import MESSAGE_SEND_TO_ALL


class Message(BaseModel):
    """base class for Message"""
    content: List[str]
    created_at: int = Field(default=int(time.time() * 1000))
    model: str = Field(default=None)
    role: str = Field(default="User")
    send_to: Set[str] = Field(default={MESSAGE_SEND_TO_ALL})
    send_from: str = Field(default="")
    cause_by: str = Field(default="")  # action name

    def to_json(self):
        """transfer object to json"""
        return vars(self)

    def to_string(self):
        """Convert the message content directly into a string"""
        if len(self.content) == 1:
            return f"{self.content[0]}"
        return f"{self.content}"

    def dump(self) -> str:
        """Convert the object to json string"""
        return json.loads(self.model_dump_json())

    def __str__(self):
        return f"{self.role}: {self.to_string()}"


class CollaborateMessage(Message):
    """Communication structure among multiple agents"""
    content: List[Union[str, list, dict]]  # Maybe it can be designed more standardized

    def to_string(self) -> str:
        """Format the message content and convert to string"""
        res = ""
        for k, v in enumerate(self.content):
            if k % 2 != 0:
                res += ": "
            if not isinstance(v, str):
                res += json.dumps(v, ensure_ascii=False)
            else:
                res += v

        return res

    def __str__(self):
        return f"{self.role}: {self.to_string()}"


class MessageQueue(BaseModel):
    """Message queue, support asynchronous updates"""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    _message_queue: Queue = PrivateAttr(default_factory=Queue)

    def pop(self) -> Optional[Message]:
        """Take one message from the queue"""
        try:
            msg = self._message_queue.get_nowait()
            if msg is not None:
                self._message_queue.task_done()
            return msg
        except QueueEmpty:
            return None

    def pop_all(self) -> List[Message]:
        """Take all messages from the queue"""
        messages = []
        while not self.is_empty():
            message = self.pop()
            if message is not None:
                messages.append(message)
        return messages

    def push(self, msg: Message):
        """Add message to queue"""
        self._message_queue.put_nowait(msg)

    def is_empty(self) -> bool:
        """Returns whether the queue is empty"""
        return self._message_queue.empty()

    async def to_json(self) -> str:
        """Convert a `MessageQueue` object to a JSON string"""
        if self.is_empty():
            return "[]"

        messages = []
        result = []
        try:
            while True:
                message = await asyncio.wait_for(self._message_queue.get(), timeout=1.0)
                if message is None:
                    break
                messages.append(message)
                result.append(message.dump())
                self._message_queue.task_done()
        except asyncio.TimeoutError:
            logging.debug("Message queue is empty, exit...")
        finally:
            for msg in messages:
                self._message_queue.put_nowait(msg)
        return json.dumps(result, ensure_ascii=False)