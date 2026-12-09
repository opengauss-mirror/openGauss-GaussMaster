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

from GaussMaster import global_vars
from GaussMaster.common.async_executor import invoke_tool
from GaussMaster.common.exceptions import CustomToolException
from GaussMaster.multiagents.agent_core.base.action import Action
from GaussMaster.multiagents.agent_core.tools import pipeline_tools, base_tools


class ExecuteTool(Action):
    name: str = "ExecuteTask"
    prefix: str = "你是一个任务执行助手，可以执行给定工具。"

    @staticmethod
    def check_params(tool, params: dict):
        func = pipeline_tools.get(tool) or base_tools.get(tool)
        tool_params = [param_dict["name"] for param_dict in func.__param_dict_list__ if param_dict["required"]]
        if set(tool_params) - set(params.keys()):
            # required parameter missing,
            # thrown CustomToolException, it will not be printed in the report.
            desc_zh = (f"工具 '{tool}' 调用失败，由于以下必选参数缺失:"
                       f" {set(tool_params) - set(params.keys())}, 请尝试重新抽取该工具的参数")
            desc_en = (f"Failed to call the tool '{tool}', the following required parameters are missing:"
                       f" {set(tool_params) - set(params.keys())}, try to re-extract parameters for this tool")
            raise CustomToolException(desc_zh if global_vars.LANGUAGE == 'zh' else desc_en)

    async def run(self, role, params: dict, tool_name="", general=False):
        """call tool"""
        tool = tool_name if tool_name else self.tool_name
        logging.info(f"{self.name}: {role.name} start to call tool={tool!r}")

        params_key = json.dumps(params, sort_keys=True)

        self.check_params(tool, params)
        # Get results from cache to avoid repeated tool execution

        if not general:
            async with role.ac.env.buffer_lock:
                cache = role.ac.env.shared_buffer.get(tool)
                if cache and cache.get(params_key):
                    logging.debug("%s: Reuse tool=%s historical results", self.name, tool)
                    new_tuple = (cache[params_key][0], cache[params_key][1] + 1)
                    cache[params_key] = new_tuple
                    return cache[params_key][0]

        func = pipeline_tools.get(tool) if pipeline_tools.get(
            tool) else base_tools.get(tool)
        output = await invoke_tool(func, **params)

        # Record all tool calls to a shared environment
        # Tool name, parameter list, tool output, tool call count
        if not general:
            async with role.ac.env.buffer_lock:
                buffer = role.ac.env.shared_buffer
                # The tool already exists, the parameters are different, and new parameters need to be added
                if buffer.get(tool):
                    buffer[tool][params_key] = (output, 1)
                else:
                    buffer.update({tool: {params_key: (output, 1)}})
        return output