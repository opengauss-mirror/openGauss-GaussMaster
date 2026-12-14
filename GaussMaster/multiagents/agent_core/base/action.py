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
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class Action(BaseModel, ABC):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    prefix: str = ""  # description of the role corresponding to the Action
    desc: str = ""  # reserve
    goal: str = ""  # the action target
    echo_back: str = ""  # used for front-end step echo
    mark: str = ""  # echo identification for cloud
    llm: str = Field(default=None)

    tool_name: str = ""
    max_react_loop: int = 3

    def __init__(self, **data: Any):
        super().__init__(**data)
        if data.get("goal"):
            self.goal = data["goal"]  # Supports reset during initialization

    @classmethod
    def get_class_name(cls):
        return cls.__name__

    def set_llm(self, llm: str):
        """Set llm"""
        self.llm = llm

    def set_prefix(self, prefix):
        """Set prefix for action"""
        self.prefix = prefix

    def set_goal(self, goal):
        """Set goal for action"""
        self.goal = goal
        return self

    def get_mark(self, role):
        """Get the echo identification"""
        return self.mark

    def __str__(self):
        return self.__class__.__name__

    def __repr__(self):
        return self.__str__()

    @abstractmethod
    async def run(self, *args, **kwargs):
        """Run action"""
        pass