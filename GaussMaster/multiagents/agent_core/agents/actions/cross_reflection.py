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

from GaussMaster.llms.executor import llm_call
from GaussMaster.multiagents.agent_core.base.action import Action
from GaussMaster.multiagents.agent_core.base.memory.message import CollaborateMessage
from GaussMaster.multiagents.agent_core.tools import pipeline_tools
from GaussMaster.multiagents.agent_core.utils.exception_helper import retry_with_condition
from GaussMaster.multiagents.agent_core.utils.output_parse_util import output_parser, AgentFinish
from GaussMaster.multiagents.agent_core.utils.utils import extract_prompt_context

CROSS_REFLECTION_PROMPT = """## 用户问题
{question}

## 诊断历史
{context}

## 专家集合
{experts}

## 你的任务
诊断历史是你对用户问题的诊断与分析过程，接下来进入交叉反思阶段
请你根据专家的能力介绍，为其他任意一个专家生成解决用户问题的诊断方向与建议步骤
输出格式为如下json格式：
{{
"thought": str, //你的推理
"send_to": str, //要建议的专家名称
"task": str, //经过推理建议该专家要解决的一个子原因，即导致用户问题的一个可能原因
"tool": str|list, //任务task匹配的工具，多个工具时，使用列表
"step": str //子原因的诊断步骤，必须先获取数据，再进行分析，步骤不可以超过3步，禁止出现换行符
}}

参考样例如下：
{{
"thought": "经过分析导致用户问题的原因还有可能是IO时延等待，IO时延属于资源类问题，因此要建议的专家是resource expert",
"send_to": "resource expert",
"task": "IO延迟等待",
"tool": "rca_high_io",
"step": "1.获取IO响应时间 2.分析IO响应时间是否异常"}}
"""


class CrossReflection(Action):
    """
    Cross reflection
    """
    name: str = "CrossReflection"
    goal: str = "根据所有专家的能力介绍，为其他专家生成解决用户问题的诊断方向与建议步骤"
    echo_back: str = "交叉反思中..."

    @retry_with_condition(condition=AgentFinish)
    async def reasoning(self, user_prompt, system_prompt="") -> AgentFinish:
        """Call LLM"""
        rsp = await llm_call(user_prompt, self.llm, system_prompt)

        output = output_parser.parse_json(rsp)

        return output

    async def run(self, role):
        """Cross reflection"""
        sys_prompt = role.desc + f"\n工具集：\n {pipeline_tools.desc}"
        report = role.get_diagnosis_report()
        experts = "\n".join([name + ": " + obj.description()
                             for name, obj in role.ac.env.group.items() if name != role.name])
        context = []
        extract_prompt_context(report, context)
        user_prompt = CROSS_REFLECTION_PROMPT.format(question=role.goal,
                                                     context="\n".join(context),
                                                     experts=experts)

        rsp = await self.reasoning(user_prompt, sys_prompt)
        task = rsp.return_values
        task.update({"send_from": role.name})

        msg = CollaborateMessage(
            content=[task.get("task"), rsp],
            role=role.get_setting(),
            send_from=role.name,
            cause_by=CrossReflection.get_class_name(),
            send_to={task.get("send_to")}
        )

        return msg
