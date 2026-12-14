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
import time
from typing import ClassVar, Union

from GaussMaster.llms.executor import llm_call
from GaussMaster.multiagents.agent_core.base.action import Action
from GaussMaster.multiagents.agent_core.rag.rag import QARetrieve
from GaussMaster.multiagents.agent_core.tools import pipeline_tools, base_tools
from GaussMaster.multiagents.agent_core.utils.exception_helper import retry_with_condition
from GaussMaster.multiagents.agent_core.utils.output_parse_util import AgentAction, AgentFinish, output_parser


class ExtractParams(Action):
    name: str = "ExtractParams"
    prefix: str = "你是一个极有用的工具参数识别智能助手，可以根据告警信息与历史信息挖掘出当前所需参数的值"

    EXTRACT_PROMPT: ClassVar[str] = """
## 告警信息
{question}

## 历史上下文
{context}

## 当前时间
{time}
若提示最近x分钟，则在上述时间基础往前推进x分钟

## 需要的参数
{params}

## 你的任务
请根据以下要求生成JSON格式输出，不要包含任何其他文本或说明
{{
    "param1": value1, \\ 提取到的参数1与值
    "param2": value2, \\ 提取到的参数2与值
}}

注意：
1.涉及时间的参数，时间格式为%Y-%m-%d %H:%M:%S
2.请严格按照给定信息输出字符串，保留所有标点符号
3.参数值有可选范围时，必须从可选范围中选择一个！！
4.参数中有建议值时，优先选择建议值
    """

    EXTRACT_METRIC_PROMPT: ClassVar[str] = """## 用户问题
{goal}

## 历史上下文
{context}

## 参数说明
{param}

## 指标名称与指标映射关系
{metrics}

## 输出格式
{{
    "thought": string, //你的推理
    "action": "Final Answer", //该值为固定值
    "action_input": string|list //指标名称，若无匹配指标名称则空字符串或空列表，多个参数时必须用列表
}}

根据给定的指标映射关系与参数说明，按照上述输出格式识别用户问题中要获取的指标对应的指标名称。
注意参数说明中指定的约束必须严格遵守，参数有可选范围时，必须从可选范围中选择一个！
    """
    EXTRACT_GUC_PARAMETER_ZH: ClassVar[str] = """
## 用户问题
{question}对应的guc参数是什么

## 上下文
{context}

## 输出格式
请从上下文信息中查询与用户问题内容相关的数据库GUC参数名称，并按以下规则返回结果：
1. 如果相关信息由独立的GUC参数控制（如`work_mem`），直接返回该参数名称。
2. 如果相关信息是组合型GUC参数值的一部分（如`thread_pool_attr`的值格式为`thread_num, group_num, cpubind_info`），
无论询问的是哪个部分（如`thread_num`、`group_num`或`cpubind_info`），均返回该组合型GUC参数的名称。
3. 请根据信息精确返回，如果提问的是线程池总数相关的问题，应该返回thread_pool_attr，而不是thread_pool_stream_attr，因为thread_pool_stream_attr是stream线程池相关的，信息量更大。
4. 若信息中包含多个GUC参数，则用符号'&'隔开

仅返回结果，无需其他解释或附加内容。
"""

    @retry_with_condition(condition=AgentFinish)
    async def reasoning(self, user_prompt) -> AgentFinish:
        """Call LLM"""

        res = await llm_call(user_prompt, self.llm, self.prefix)
        parsed_params = output_parser.parse_json(res)

        return parsed_params

    @retry_with_condition(condition=AgentFinish)
    async def reasoning_metric_name(self, user_prompt, sys_prompt) -> AgentFinish:
        """Analyze the metric names of DBMind"""
        res = await llm_call(user_prompt, self.llm, sys_prompt)
        rsp = output_parser.parse_action(res)

        return rsp

    async def retrieve_guc_parameter_by_rag(self, context) -> str:
        """Retrieve guc parameter names from the base knowledge"""
        retrieve_engine = QARetrieve()
        _, chunk = await retrieve_engine.search(context)

        # Collect related chunks
        columns = retrieve_engine.text_field
        searched_res = [answer[columns.index('text')] for answer in chunk]
        user_prompt = self.EXTRACT_GUC_PARAMETER_ZH.format(question=context, context='\n'.join(searched_res))
        guc_parameter = await llm_call(user_prompt, self.llm,
                                       '你是一个文字分析助手，能够从给定片段中提炼出用户想要的信息')

        return guc_parameter.strip()

    async def _extract_metric(self, tool, tool_params, role, step, context):
        # If there is a metric in the parameter, you need to identify the metric first
        key = ""
        metric = None
        if "metric" in tool_params or "metric_name" in tool_params:
            key = "metric" if tool_params.get("metric") else "metric_name"

            metric_prompt = self.EXTRACT_METRIC_PROMPT.format(goal=step,
                                                              context=context,
                                                              param=tool_params[key],
                                                              metrics=json.dumps(role.metrics,
                                                                                 indent=4,
                                                                                 ensure_ascii=False))

            metric_res = await self.reasoning_metric_name(metric_prompt, "你是一个指标名称匹配助手")
            # The number of indicators extracted is 0-n
            if metric_res.return_values:
                metric = metric_res.return_values

            # remove this param
            tool_params.pop(key)

            # append metric info, provide a basis for the next step of reasoning
            context += f'\nuser: 当前指标为{metric}' if metric else ""

        elif tool == 'get_guc_parameter':
            metric = await self.retrieve_guc_parameter_by_rag(step)
        return key, metric, context

    async def run(self, role, step, tool, context: str = "") -> Union[AgentFinish, AgentAction]:
        """
        Extract tool parameters
        @param role: Requires user questions in the role and the name of the metric supported by the role
        @param step: currently executing step
        @param tool: tool name
        @param context: relevant history context
        """

        func = pipeline_tools.get(tool) or base_tools.get(tool)
        if not func:
            return AgentFinish(f"工具提取失败，该工具不存在:{tool}", "")
        tool_params = {param_dict["name"]: param_dict["description"] for param_dict in func.__param_dict_list__}
        if not tool_params:
            return AgentAction(tool, {}, "")

        key, metric, context = await self._extract_metric(tool, tool_params, role, step, context)

        # Extract all parameters
        params_str = json.dumps(tool_params, indent=4, ensure_ascii=False)

        if tool != 'get_guc_parameter':
            rsp = await self.reasoning(self.EXTRACT_PROMPT.format(
                params=params_str, question=role.goal, time=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()), context=context, goal=step
            ))
            rsp = rsp.return_values
        else:
            rsp = {"name": metric}

        # Verify required parameters
        req_param = [param_dict["name"] for param_dict in func.__param_dict_list__ if
                     param_dict["required"] and param_dict["name"] != key]
        if set(req_param) - rsp.keys():
            lines = []
            for k in tool_params.keys() - rsp.keys():
                lines.append(f"{k}:{tool_params[k]}")
            params_str = '\n'.join(lines)
            return AgentFinish(f"工具tool={tool!r}执行失败,由于模型输出的json键中未包含如下参数名称:\n{params_str}\n", "")

        # Avoid extracting redundant parameters
        res_rsp = {key: rsp.get(key) for key in tool_params.keys()}
        if key and metric:
            res_rsp.update({key: metric})
        logging.info(f"The parameter identification of tool={tool!r} in step={step!r} is completed:{res_rsp}")
        return AgentAction(tool, res_rsp, "")