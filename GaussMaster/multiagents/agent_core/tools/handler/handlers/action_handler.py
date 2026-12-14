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

"""Action Handler Class"""

import inspect

from GaussMaster import global_vars
from GaussMaster.common.async_executor import invoke_tool
from GaussMaster.common.utils.base import timer_decorator
from GaussMaster.multiagents.agent_core.tools.handler.base import AbstractHandler
from GaussMaster.multiagents.agent_core.tools.handler.tool_env import ToolEnvironment
from GaussMaster.utils.ui_output_util import formatter_progress


@timer_decorator
async def call_tool(tool_name: str, params=None):
    """
    With the tool_name and params ready, start calling the tool
    """
    if params is None:
        params = {}
    tool_func = global_vars.tools_registry.get(tool_name)
    function_result = await invoke_tool(tool_func, **params)
    return function_result


class ActionHandler(AbstractHandler):
    """ActionHandler"""

    async def invoke(self, env: ToolEnvironment):
        yield [formatter_progress('工具调用中...')]
        tool_result = await call_tool(env.target_tool.get('tool_name'), env.target_tool.get('arguments', {}))
        yield tool_result