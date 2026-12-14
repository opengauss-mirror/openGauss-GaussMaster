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
from __future__ import annotations

import ast
import json
from enum import Enum
from typing import Set

from pydantic import BaseModel, ConfigDict, Field

from GaussMaster.llms.executor import llm_call
from GaussMaster.multiagents.agent_core.base.action import Action
from GaussMaster.multiagents.agent_core.base.memory.conversation import AgentMemory
from GaussMaster.multiagents.agent_core.base.memory.message import CollaborateMessage
from GaussMaster.multiagents.agent_core.base.plan.plan import Plan, Stage, StageResult
from GaussMaster.multiagents.agent_core.schema import Report
from GaussMaster.multiagents.agent_core.tools import base_tools
from GaussMaster.multiagents.agent_core.utils.exception_helper import retry_with_condition
from GaussMaster.multiagents.agent_core.utils.output_parse_util import output_parser, AgentFinish
from GaussMaster.multiagents.agent_core.tools import pipeline_tools

RECORD_HISTORY = """
## 用户请求
{goal}
## 历史上下文
{context}
"""

GENERAL_PLAN_STAGE = """
## 全量工具集说明
{tools}

## 用户问题
{task}

## 历史上下文
当前计划
{plan}

当前步骤
{stage}

诊断过程
{context}

## 你的任务
输出下面格式的列表，除此之外不要有其他任何信息
```json
[
    {{
        "stage_id": str, \\\\ 计划中每个步骤的唯一标识符，可以是序数
        "dependent_stage_ids": list[str], \\\\ 该步骤的先决条件对应步骤的标识符id列表,没有则为空
        "instruction": str, \\\\ 在这个步骤中你应该做什么，一个简短的短语或句子，不可以与之前步骤中相同
        "tool": str \\\\ 该步骤匹配的工具名称, 没有匹配的工具请置空
    }},
    ...
]
```
"""


class GeneralDraftPlan(Action):
    """Generate plans based on user questions"""
    name: str = "GeneralDraftPlan"
    prefix: str = "你是一个极有用的任务步骤规划师，可以根据提供的工具编排出一个完整的诊断计划解决用户的问题"

    @retry_with_condition(condition=AgentFinish)
    async def reasoning(self, user_prompt) -> str:
        """1. Model reasoning 2. Analysis results"""
        rsp = await llm_call(user_prompt, self.llm, self.prefix)

        output = output_parser.parse_code(rsp)

        ast.literal_eval(output)
        return output

    async def run(self, context: str, user_req, plan: Plan):
        stages = [stage.model_dump() for stage in plan.stages]
        stages = json.dumps(stages, indent=4, ensure_ascii=False)
        current_stage = plan.current_stage.model_dump_json(indent=4) if plan.current_stage else {}
        user_prompt = GENERAL_PLAN_STAGE.format(tools=base_tools.desc,
                                                task=plan.goal,
                                                plan=stages,
                                                stage=current_stage,
                                                context=context)
        rsp = await self.reasoning(user_prompt)

        return rsp


TOOL_MATCH_AND_EXTRACT_PARAM = """
## 上下文
{context}

## 用户问题
{question}

## 全量工具集及其工具说明
{tools}

## 当前已选择的工具
{tool}

## 回复格式指导
当生成回复时，请使用下面两种格式之一进行输出：
**格式 1:**
如果匹配到工具，使用该格式。
{{
    "thought": string, \\\\ 根据你的目标和注意事项输出你的推理，你应该怎么做
    "action": string \\\\ 工具名称
}}

**格式 2:**
如果你未匹配到工具直接返回下面格式。
{{
    "action": "Final Answer",
    "action_input": "未匹配到合适工具"
}}

## 推理步骤示例
1.判断已选择的工具是否匹配用户的问题
2.若匹配则按回复格式指导输出
3.若不匹配，或已选择的工具为空，则从全量工具集中选择能够解决该问题的工具
4.若工具集中无可匹配的工具，则按回复格式指导输出
"""

SYSTEM_PROMPT = """{role}
"""

STAGE_PROMPT = """
## 全量工具集说明
{tools}
根据历史上下文数据，直接利用大模型给出分析答案: GenerateAnswer

## 用户问题
判断是否存在{task}故障

## 计划指导
{knowledge}

## 历史上下文
{context}

注意：上述分析步骤中数据相关的图展示的内容略过

## 回复格式指导, 必须为markdown格式！！
```json
{{
    "stage_id": str, \\\\ 序数，计划中每个步骤的唯一标识符，基于上下文顺序递增，不行重复！
    "dependent_stage_ids": list[str], \\\\ 该步骤的先决条件对应步骤的标识符id列表,没有则为空
    "instruction": str, \\\\ 在这个步骤中你应该做什么，一个简短的短语或句子，不可以与之前步骤中相同
    "tool": str \\\\ 该步骤匹配的工具名称
}}
```

根据计划指导与历史上下文推理当前步骤，注意每次只规划一步。
计划指导中有steps信息时，严格按照steps信息推理下一步，计划指导为空时建议步骤为先获取与问题强相关的数据，再分析数据是否异常。
上一步属于自然语言作为输出的步骤时(如获取日志)，则下一步调用文字类分析工具GenerateAnswer。若上一步是时序数据则调用时序分析工具。
当没有工具可以支持继续分析时则结束任务。
若判断你的任务已完成，则stage_id设置为"-1"，instruction为你的分析，"tool"字段设置为"GenerateAnswer"。
请注意：禁止重复生成相同含义的步骤。stage_id必须顺序递增，不行与历史重复！
"""

PLAN_STAGE = """
## 全量工具集说明
{tools}

## 要解决的子问题
是否存在{task}故障问题，存在则分析其故障原因

## 计划指导
{knowledge}

## 历史上下文
当前计划
{plan}

当前步骤
{stage}

诊断过程
{context}

## 你的任务
输出下面格式的列表，除此之外不要有其他任何信息
```json
[
    {{
        "stage_id": str, \\\\ 计划中每个步骤的唯一标识符，可以是序数
        "dependent_stage_ids": list[str], \\\\ 该步骤的先决条件对应步骤的标识符id列表,没有则为空
        "instruction": str, \\\\ 在这个步骤中你应该做什么，一个简短的短语或句子，不可以与之前步骤中相同
        "tool": str \\\\ 该步骤匹配的工具名称, 没有匹配的工具请置空
    }},
    ...
]
```

## 推理指引
1.分析提供的工具与计划指导，当给定的某条计划指导的每一步都有匹配的工具则选择该计划
2.若不存在上述场景，我将选择能够保证数据获取步骤有匹配的工具的计划
3.判断获取的数据属于时序数据类，下一步我将调用时序异常识别工具
4.若数据非时序，类似如日志类、视图表类等，当没有匹配的工具时可调用GenerateAnswer文字工具进行文字分析
5.分析后判断整个现有数据是否有效解决给定的子问题，能的话结束本次计划，否则继续创建新的计划
"""


class DraftPlan(Action):
    name: str = "DraftPlan"
    prefix: str = "你是一个极有用的数据库诊断步骤规划师，可以根据提供的计划指导生成一个完整计划或者修改一个已存在的计划并为每步匹配对应的工具"

    @retry_with_condition()
    async def reasoning(self, user_prompt) -> str:
        """1. Model reasoning 2. Analysis results"""
        rsp = await llm_call(user_prompt, self.llm, self.prefix)
        output = output_parser.parse_code(rsp)
        ast.literal_eval(output)
        return output

    async def run(self, context, user_req, plan: Plan, tool_chain="", max_stages: int = 5) -> str:
        """generate a whole plan"""
        if tool_chain:
            inst = pipeline_tools.get_spec_desc(tool_chain)\
                if isinstance(tool_chain, str) else pipeline_tools.get_spec_desc(tool_chain[0])
            return json.dumps([{"stage_id": "1",
                                "dependent_stage_id": "",
                                "instruction": inst,
                                "tool": tool_chain}], ensure_ascii=False)
        stages = [stage.model_dump() for stage in plan.stages]
        stages = json.dumps(stages, indent=4, ensure_ascii=False)
        current_stage = plan.current_stage.model_dump_json(indent=4) if plan.current_stage else {}
        knowledge = [str(v.model_dump()) for v in plan.knowledge]
        user_prompt = PLAN_STAGE.format(tools=base_tools.desc,
                                        task=plan.goal,
                                        knowledge="\n".join(knowledge),
                                        plan=stages,
                                        stage=current_stage,
                                        context=context,
                                        max_stages=max_stages)
        rsp = await self.reasoning(user_prompt)

        return rsp


class DraftStage(Action):
    name: str = "DraftStage"
    prefix: str = "你是一个极有用的数据库诊断步骤规划师，可以根据提供的计划指导与历史进度规划出当前该执行的步骤与该步骤要使用的工具。"

    @retry_with_condition(condition=AgentFinish)
    async def reasoning(self, user_prompt, sys_prompt) -> AgentFinish:
        """1. Model reasoning 2. Analysis results"""
        rsp = await llm_call(user_prompt, self.llm, sys_prompt)
        output = output_parser.parse_json(rsp)
        return output

    async def run(self, context, plan: Plan, tool_chain="") -> str:
        """generate a stage of plan"""
        if tool_chain:
            inst = pipeline_tools.get_spec_desc(tool_chain)\
                if isinstance(tool_chain, str) else pipeline_tools.get_spec_desc(tool_chain[0])
            return json.dumps([{"stage_id": "1",
                                "dependent_stage_id": [],
                                "instruction": inst,
                                "tool": tool_chain}], ensure_ascii=False)
        knowledge = [str(i+1) + '. ' + str(v.model_dump()) for i, v in enumerate(plan.knowledge)]
        sys_prompt = SYSTEM_PROMPT.format(role=self.prefix, tools=base_tools.desc)
        user_prompt = STAGE_PROMPT.format(task=plan.goal, context=context, tools=base_tools.desc,
                                          knowledge='\n'.join(knowledge))
        rsp = await self.reasoning(user_prompt, sys_prompt)

        rsp = json.dumps([rsp.return_values], ensure_ascii=False)
        return rsp


def update_plan_from_rsp(rsp: str, current_plan: Plan):
    """Update plan stage information"""
    rsp = ast.literal_eval(rsp)
    stages = [Stage(**stage) for stage in rsp]

    if len(stages) == 1 or stages[0].dependent_stage_ids:
        # stages[0].dependent_stage_ids indicates that the generated plan is not a complete plan.
        # In this case, only one step will be updated in both modes.

        # handle a single task
        if current_plan.has_stage_id(stages[0].stage_id):
            # replace an existing task
            current_plan.replace_stage(stages[0])
        else:
            # append one task
            current_plan.append_stage(stages[0])
    else:
        # add tasks in general
        current_plan.add_stages(stages)


class PlanReactMode(str, Enum):
    PLAN_AND_ACT = "plan_and_act"  # plan -> act -> act...
    REACT = "react"  # reasoning -> act -> reasoning -> act
    GENERAL_PLAN_AND_ACT = "general_plan_and_act"  # common mode

    @classmethod
    def values(cls):
        return [item.value for item in cls]


class Planner(BaseModel):

    model_config = ConfigDict(arbitrary_types_allowed=True)

    user_requirement: str
    plan: Plan
    working_memory: AgentMemory = Field(
        default_factory=AgentMemory
    )  # Used to cache the intermediate results of task steps, which should be discarded after each task is completed.
    report: Report = Field(default_factory=Report)  # Cache front-end echo data
    auto_run: bool = False
    max_stage: int = 4
    mode: PlanReactMode = Field(default=PlanReactMode.REACT)
    llm: str

    @property
    def current_stage(self):
        return self.plan.current_stage

    @property
    def current_task_id(self):
        return self.plan.current_stage_id

    async def update_plan(self, func_name="", is_init=False):
        """Update the entire plan or the next step"""
        plan_confirmed = False
        while not plan_confirmed:
            context = self.working_memory.get_messages_content()
            if self.mode == PlanReactMode.REACT:
                rsp = await DraftStage(llm=self.llm).run(context,
                                                         self.plan,
                                                         tool_chain=func_name if is_init else "")
            elif self.mode == PlanReactMode.PLAN_AND_ACT:
                rsp = await DraftPlan(llm=self.llm).run(context,
                                                        self.user_requirement,
                                                        self.plan,
                                                        tool_chain=func_name if is_init else "")
            else:
                rsp = await GeneralDraftPlan(llm=self.llm).run(context,
                                                               self.user_requirement,
                                                               self.plan)

            await self.working_memory.add_message(CollaborateMessage(content=[rsp], role="assistant"))
            # update plan
            update_plan_from_rsp(rsp, self.plan)

            _, plan_confirmed = await self.ask_review()
        if self.mode == PlanReactMode.PLAN_AND_ACT:
            # In plan_and_act mode, the entire plan is generated each time.
            # To avoid redundancy of the act_on_stage prompt,
            # working_memory only records the execution feedback of each step.
            self.working_memory.clear()

    async def process_stage_result(self, stage_result: StageResult, loop: int):
        """
        Update the step information in the plan and decide
        the next step based on whether the stage is successful.
        """

        last_stage_id = self.current_stage.stage_id
        if stage_result.is_success:
            # Update the steps of the process and record the progress
            await self.confirm_stage(self.current_stage, stage_result)
        elif self.mode == PlanReactMode.PLAN_AND_ACT and loop <= self.max_stage:
            await self.update_plan()
            return
        if self.mode == PlanReactMode.REACT and last_stage_id != "-1" and loop <= self.max_stage:
            # In react mode, if the final step has not been reached, the path needs to be re-planned.
            await self.update_plan()
        # The retry mechanism should be considered later...

    async def ask_review(self, auto_run: bool = True):
        """
        For task review, we can consider supporting human confirmation or automatic review,
        which will be considered later.
        """
        auto_run = auto_run or self.auto_run
        if not auto_run:
            return "", True
        return "", True

    async def confirm_stage(self, stage: Stage, stage_result: StageResult):
        """Update step status information in the plan"""
        stage.update_stage_result(stage_result=stage_result)
        self.plan.finish_current_stage()

    def get_useful_memories(self, exclude_field: Set = None) -> str:
        """Obtain the execution process of this plan"""
        context = [stage.model_dump(exclude=exclude_field) for stage in self.plan.stages if stage.is_finished]
        content = RECORD_HISTORY.format(goal=self.plan.goal, context=context)
        return content