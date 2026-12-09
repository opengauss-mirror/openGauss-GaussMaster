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

"""ParamInferringHandler"""
import json
import logging
from datetime import datetime

from GaussMaster import global_vars
from GaussMaster.common.utils.base import adjust_timezone, timer_decorator
from GaussMaster.global_vars import LANGUAGE
from GaussMaster.llms.llm_utils import LLMMsgKey, LLMRole, WEEK_ZH, LLMType
from GaussMaster.llms.prompt import TOOL_INTERACT_ZH, TOOL_INTERACT_EN
from GaussMaster.multiagents.agent_core.prompts.dba_prompt import construct_extract_tool_params_prompt
from GaussMaster.multiagents.agent_core.tools import base_tools
from GaussMaster.multiagents.agent_core.tools.handler.base import AbstractHandler
from GaussMaster.multiagents.agent_core.tools.handler.tool_env import ToolEnvironment, ChainStrategy
from GaussMaster.utils.parse import output_parser
from GaussMaster.utils.ui_output_util import formatter_progress

WEEK_ZH = "一二三四五六日"
WEEK_CN = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']


@timer_decorator
async def inference_param(env: ToolEnvironment):
    intent_tool_name = env.target_tool.get('tool_name')
    tools_list = [base_tools.get(intent_tool_name).__detail_openapi__]
    llm_type = env.llm.llm_type
    if llm_type == LLMType.PANGUCLOUD:
        target_tool_des = json.dumps(base_tools.get(intent_tool_name).__detail_with_param_dict__)
        target_tool_des = target_tool_des.replace('{', '{{').replace('}', '}}')
    else:
        target_tool_des = base_tools.get(intent_tool_name).__detail_with_param_str__

    tz = adjust_timezone(global_vars.configs.get('TIMEZONE', 'tz'))
    propose_prompt_dict = {
        "year": str(datetime.now(tz).year),
        "date": str(datetime.now(tz).date()),
        "current": str(datetime.now(tz).strftime('%Y-%m-%d %H:%M:%S')),
        "weekday": f"星期{WEEK_ZH[datetime.now(tz).weekday()]}" if LANGUAGE == 'zh'
                    else WEEK_CN[datetime.now(tz).weekday()]
    }
    if llm_type == LLMType.PANGUCLOUD:
        target_tool_des = '\n'.join([target_tool_des for _ in range(5)])
    if llm_type in [LLMType.PANGUCLOUD, LLMType.PANGU, LLMType.QWEN]:
        propose_prompt_dict['functions'] = target_tool_des
        propose_prompt = TOOL_INTERACT_ZH.format(
            **propose_prompt_dict) if LANGUAGE == 'zh' else TOOL_INTERACT_EN.format(
            **propose_prompt_dict)

        if llm_type != LLMType.PANGUCLOUD:
            propose_prompt = propose_prompt.replace("<unused1><unused0>", "")

        message_inputs = [{LLMMsgKey.ROLE: LLMRole.SYSTEM, LLMMsgKey.CONTENT: propose_prompt}]
        history = []
        for qa in env.history:
            question_dict = {LLMMsgKey.ROLE: LLMRole.USER, LLMMsgKey.CONTENT: qa.question}
            history.append(question_dict)
            answer_dict = {LLMMsgKey.ROLE: LLMRole.SYSTEM, LLMMsgKey.CONTENT: qa.answer}
            if qa.function_call:
                # Mindie doesn't support FUNCTION_CALL: answer_dict[LLMMsgKey.FUNCTION_CALL] = qa.function_call
                answer_dict[LLMMsgKey.CONTENT] = qa.function_call
            history.append(answer_dict)
        message_inputs.extend(history)
        message_inputs.append({LLMMsgKey.ROLE: LLMRole.USER, LLMMsgKey.CONTENT: env.question})
        content_resp, function_call = await env.llm.invoke_with_tools(message_inputs, tools_list)
    else:
        prompt = construct_extract_tool_params_prompt(
            user_question=env.question,
            tools_description=target_tool_des,
            qa_history=env.history,
            time_args=propose_prompt_dict
        )
        message_inputs = [{LLMMsgKey.ROLE: LLMRole.USER, LLMMsgKey.CONTENT: prompt}]
        result, _ = await env.llm.invoke(message_inputs)
        arguments, success = output_parser.parse_params(result)
        if success:
            content_resp = f'将调用工具{intent_tool_name}'
            function_call = {'name': intent_tool_name, 'arguments': arguments}
        else:
            content_resp = f'工具参数解析失败，请重新提供参数：{result}'
            function_call = {}

    return content_resp, function_call


class ParamInferringHandler(AbstractHandler):
    """ParamInferringHandler"""

    async def invoke(self, env: ToolEnvironment):
        """ParamInferringHandler starts to infer arguments"""

        logging.info('ParamInferringHandler is working.')
        if env.strategy == ChainStrategy.InferenceParam:
            intention_tool_name = env.target_tool.get('tool_name')
            target_tool = global_vars.tools_registry.get(intention_tool_name, None)
            yield [formatter_progress(target_tool.__detail_with_param_str__)]
            yield [formatter_progress('提取参数中...')]
            content_resp, function_call = await inference_param(env)
            if env.function_call:
                env.function_call['arguments'].update(function_call.get('arguments', {}))
            else:
                env.function_call = function_call
            env.response = content_resp
            yield [formatter_progress(
                '提取到的参数是：' + json.dumps(env.function_call.get('arguments', {}), ensure_ascii=False))]
            env.strategy = ChainStrategy.ParamValidator
            from GaussMaster.multiagents.agent_core.tools.handler.handlers.param_checker_handler import \
                ParamCheckerHandler
            self.set_next(ParamCheckerHandler())