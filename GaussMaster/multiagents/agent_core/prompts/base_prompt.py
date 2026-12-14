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


PREFIX_TEMPLATE_ZH = """你的名字是{name}，你可以{profile}， 你的任务是{goal}"""
PREFIX_TEMPLATE_EN = """You are a {name}, you can {profile}, your goal is {goal}."""

THINK_TEMPLATE = """## History context
{context}

## The previous stage you performed
{last_state}

## Your task
Based on the history context, you can decide which step to enter or stay at.
Please select the next step you need to take from the following steps:
{steps}

Just answer a number between 0-{n_states} and choose the most appropriate step based on your understanding of the dialogue progress.
Please note that the answer only needs a number and no other text is needed.
If you think you have completed your goal and do not need to enter any stage, return -1.
Do not include any other text or instructions.
"""

THINK_TEMPLATE_ZH = """
## 历史上下文
{context}

## 你执行过的上一阶段
{last_state}

## 你的任务
根据历史上下文，你可以决定进入或停留在哪个步骤。
请从以下步骤中选择下一步需要进行的步骤:
{steps}

只需回答0-{n_states}之间的一个数字，根据对话进度的理解选择最适合的步骤。
请注意，答案只需要一个数字，不需要添加任何其他文字。
如果你认为你已经完成了你的目标，不需要进入任何阶段，返回-1。
不行包含任何其他文本或说明。
"""