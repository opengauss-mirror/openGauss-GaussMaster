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

from typing import NamedTuple

from GaussMaster.llms.executor import llm_call
from GaussMaster.multiagents.agent_core.base.action import Action
from GaussMaster.multiagents.agent_core.utils.exception_helper import retry_with_condition

SYSTEM_PROMPT = """你是一个数据库故障诊断过程分析助手，能在给定的数据中分析出想要的信息
"""

USER_PROMPT = """## 历史上下文
{context}

## 你的任务
现在你需要根据历史上下文，给出任务【{step}】的答案，答案尽量简洁
如果根据给定的上下文足以分析出答案，则直接输出
如果由于数据有限无法分析出任务的答案，输出你还需要获取什么数据
如果是超出你能力范围无法确认，则告诉用户需要开发具备什么功能的工具
"""


class GenerateAnswer(Action):
    name: str = "GenerateAnswer"
    goal: str = "根据历史上下文分析问题的答案"

    @retry_with_condition()
    async def reasoning(self, user_prompt, sys_prompt=''):
        """ 1.构造prompt 2.模型推理 3.解析结果 """
        rsp = await llm_call(user_prompt, self.llm, sys_prompt)

        return rsp

    async def run(self, history, step) -> NamedTuple:
        """
        Using LLM to analyze answers to questions
        """
        res = await self.reasoning(USER_PROMPT.format(step=step, context=history), SYSTEM_PROMPT)
        return res