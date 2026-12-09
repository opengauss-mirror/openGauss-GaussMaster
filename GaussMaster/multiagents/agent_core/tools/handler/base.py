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

"""Base class for all handlers."""
# Postponed Evaluation of Annotations: used in python 3.7-3.9
from __future__ import annotations

import logging
from abc import ABC, abstractmethod

from GaussMaster.multiagents.agent_core.tools.handler.tool_env import ToolEnvironment


class Handler(ABC):
    """
    Base Handler
    """

    @abstractmethod
    def set_next(self, handler: Handler) -> Handler:
        """set next handler."""
        pass

    @abstractmethod
    async def invoke(self, env):
        """do something"""
        pass


class AbstractHandler(Handler):
    """
    Abstract Handler
    """

    _next_handler: Handler = None

    def set_next(self, handler: Handler) -> Handler:
        """set next handler."""
        self._next_handler = handler
        logging.info(f'Specify the next handler as {handler}')
        # Returning a handler from here will let us link handlers in a convenient way
        return handler

    def get_next_handler(self):
        """return the next handler."""
        return self._next_handler

    @abstractmethod
    async def invoke(self, env: ToolEnvironment):
        """The handler start to do something according to current environment."""
        pass