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

"""ToolSelectionHandler"""
import json

from GaussMaster import global_vars
from GaussMaster.common.metadatabase.dao.dao_interaction_memory import save_qa_record
from GaussMaster.common.utils.base import timer_decorator
from GaussMaster.global_vars import LANGUAGE
from GaussMaster.llms.llm_utils import LLMMsgKey, LLMRole, LLMType
from GaussMaster.llms.prompt import TOOL_DES_ZH, TOOL_INTERACT_EN
from GaussMaster.multiagents.agent_core.tools.handler.base import AbstractHandler
from GaussMaster.multiagents.agent_core.tools.handler.handlers.param_checker_handler import ParamCheckerHandler
from GaussMaster.multiagents.agent_core.tools.handler.tool_env import ToolEnvironment, ChainStrategy, FinishReason
from GaussMaster.multiagents.agent_core.tools import base_tools
from GaussMaster.utils.ui_output_util import formatter_str, formatter_progress


@timer_decorator
async def infer_tool_name(env: ToolEnvironment):
    """
    infer tool_name according to question
    """

    if env.llm.llm_type == LLMType.PANGUCLOUD:
        _, detail_without_param_dict_list = base_tools.detail_dict_list
        tools_des = '\n'.join([json.dumps(tool_des, ensure_ascii=False) for tool_des in detail_without_param_dict_list])
        tools_des = tools_des.replace('{', '{{').replace('}', '}}')
    else:
        _, detail_without_param_str_list = base_tools.detail_str_list
        tools_des = '\n'.join(detail_without_param_str_list)

    tools_des_prompt = (TOOL_DES_ZH.format(functions=tools_des) if LANGUAGE == 'zh'
                        else TOOL_INTERACT_EN.format(functions=tools_des))
    message_input = [
        {LLMMsgKey.ROLE: LLMRole.SYSTEM, LLMMsgKey.CONTENT: tools_des_prompt},
        {LLMMsgKey.ROLE: LLMRole.USER, LLMMsgKey.CONTENT: env.question},
    ]
    tool_name, _ = await env.llm.invoke(message_input)
    return tool_name.strip()


def check_has_valid_tool(tool_name):
    """
    check whether the question can be tackled by given tools
    :return: 1: whether the question can be tackled by given tools, 2: target_tool detail description
    """
    target_tool = global_vars.tools_registry.get(tool_name, None)
    return target_tool is not None


class ToolSelectionHandler(AbstractHandler):
    """ToolSelectionHandler"""

    async def invoke(self, env: ToolEnvironment):
        tool_list = set()
        yield [formatter_progress('工具匹配中...')]
        matched_tool = await infer_tool_name(env)
        is_valid = check_has_valid_tool(matched_tool.strip())
        if not is_valid:
            toolset = list(global_vars.tools_registry.keys())
            for tool_name in toolset:
                if tool_name in matched_tool:
                    tool_list.add(tool_name)
            if len(tool_list) != 1:
                content_resp = '用户提问的问题无法用第三方工具解答。'
                await save_qa_record(env.user_id, env.session_id, env.question, llm_name=env.llm.name,
                                     answer=content_resp, finish_reason=FinishReason.Unsupported.value, times=1)
                yield [formatter_str(content_resp)]
            else:
                final_tool_name = tool_list.pop().strip()
                yield [formatter_progress('需要用到的工具是：' + final_tool_name)]
                param_dict_list = global_vars.tools_registry.get(final_tool_name).__param_dict_list__
                param_name_list = [item.get('name') for item in param_dict_list]
                env.target_tool = {
                    'tool_name': final_tool_name,
                    'param_name_list': param_name_list
                }
                env.strategy = ChainStrategy.ParamChecker
                self.set_next(ParamCheckerHandler())
        else:
            yield [formatter_progress('需要用到的工具是：' + matched_tool.strip())]
            param_dict_list = global_vars.tools_registry.get(matched_tool.strip()).__param_dict_list__
            param_name_list = [item.get('name') for item in param_dict_list]
            env.target_tool = {
                'tool_name': matched_tool.strip(),
                'param_name_list': param_name_list
            }
            env.strategy = ChainStrategy.ParamChecker
            self.set_next(ParamCheckerHandler())