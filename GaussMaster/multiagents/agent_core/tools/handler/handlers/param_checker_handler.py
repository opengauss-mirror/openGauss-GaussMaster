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

"""ParamCheckerHandler"""
import json
import logging

from GaussMaster import global_vars
from GaussMaster.common.metadatabase.dao.dao_interaction_memory import save_qa_record
from GaussMaster.multiagents.agent_core.tools.handler.base import AbstractHandler
from GaussMaster.multiagents.agent_core.tools.handler.handlers.action_handler import ActionHandler
from GaussMaster.multiagents.agent_core.tools.handler.handlers.param_inferring_handler import ParamInferringHandler
from GaussMaster.multiagents.agent_core.tools.handler.tool_env import ToolEnvironment, ChainStrategy, FinishReason
from GaussMaster.multiagents.tools.utils import has_correct_params
from GaussMaster.utils.ui_output_util import formatter_str


def check_is_no_param_tool(tool_name):
    """
    check whether the tool need params
    :param tool_name: tool name inferred by llm
    :return: 1: is no_param tool 2: response content 3: tool_dict
    """
    target_tool = global_vars.tools_registry.get(tool_name, None)
    # no_param tool doesn't need to extract param
    if target_tool and len(target_tool.__param_dict_list__) == 0:
        return True
    return False


def verify_arguments(function_call: dict = None):
    """
    Check whether the arguments of function_call are correct
    :param function_call: function_call result inferred by llm
    :return:1. whether is correct, 2. correct_params, 3. need_prams
    """
    func_name = function_call.get('name')
    try:
        arguments = json.loads(function_call.get('arguments'))
    except TypeError:
        arguments = function_call.get('arguments')
    return has_correct_params(arguments, global_vars.tools_registry.get(func_name))


class ParamCheckerHandler(AbstractHandler):
    """ParamCheckerHandler"""

    async def invoke(self, env: ToolEnvironment):
        """ParamCheckerHandler check the params inferred by LLM"""

        logging.info('ParamCheckerHandler is working.')
        tool_name = env.target_tool.get("tool_name")
        if env.strategy == ChainStrategy.ParamChecker:
            if check_is_no_param_tool(tool_name):
                function_call = {
                    'name': tool_name,
                    'arguments': {}
                }
                env.function_call = function_call
                env.target_tool.update({'arguments': {}})
                response = f'将为您调用工具{tool_name}'
                await save_qa_record(env.user_id, env.session_id, env.question, llm_name=env.llm.name, answer=response,
                                     intention_tool=env.target_tool, function_call=function_call,
                                     finish_reason=FinishReason.ToolCall.value)
                self.set_next(ActionHandler())
            else:
                env.target_tool['need_no_param'] = False
                env.strategy = ChainStrategy.InferenceParam
                self.set_next(ParamInferringHandler())
        elif env.strategy == ChainStrategy.ParamValidator:
            if not env.function_call:
                env.function_call = {
                    'name': env.target_tool.get('tool_name'),
                    'arguments': {}
                }
            else:
                env.function_call.update({'name': env.target_tool.get('tool_name')})
            is_complete_params, correct_params, _ = verify_arguments(env.function_call)
            if not is_complete_params:
                times = env.times + 1
                finish_reason = FinishReason.NeedParam.value
                if times == 3:
                    finish_reason = FinishReason.TooManyTimes.value
                    content_resp = "请针对该工具重新进行提问"
                else:
                    content_resp = (f'工具所需参数是：{json.dumps(env.target_tool.get("param_name_list", []))}，'
                                    f'提取到的参数是：{json.dumps(env.function_call.get("arguments"))}，'
                                    f'请按照要求继续提供所需参数')
                await save_qa_record(env.user_id, env.session_id, env.question, llm_name=env.llm.name,
                                     answer=env.response, intention_tool=env.target_tool,
                                     function_call=env.function_call, finish_reason=finish_reason, times=times)
                yield [formatter_str(content_resp)]
            else:
                env.target_tool.update({'arguments': correct_params})
                function_call = {
                    'name': tool_name,
                    'arguments': correct_params if correct_params else {}
                }
                await save_qa_record(env.user_id, env.session_id, env.question, llm_name=env.llm.name,
                                     answer=env.response, intention_tool=env.target_tool, function_call=function_call,
                                     finish_reason=FinishReason.ToolCall.value, times=env.times + 1)
                env.target_tool.update({'arguments': correct_params})
                self.set_next(ActionHandler())
        else:
            logging.error(f'{env.strategy.value} is not supported.')