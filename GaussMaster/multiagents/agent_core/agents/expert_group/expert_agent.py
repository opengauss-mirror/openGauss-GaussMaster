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
import asyncio
import logging
from copy import deepcopy
from typing import Any, List

from GaussMaster.common.exceptions import CustomToolException
from GaussMaster.llms.executor import llm_call
from GaussMaster.multiagents.agent_core.agents.actions.agent_summarize import AgentSummarize
from GaussMaster.multiagents.agent_core.agents.actions.cross_reflection import CrossReflection
from GaussMaster.multiagents.agent_core.agents.actions.diag_end import DiagEnd
from GaussMaster.multiagents.agent_core.agents.actions.execute_tool import ExecuteTool
from GaussMaster.multiagents.agent_core.agents.actions.generate_answer import GenerateAnswer
from GaussMaster.multiagents.agent_core.agents.actions.notify_summarize import NotifySummarize
from GaussMaster.multiagents.agent_core.agents.actions.recruit_agents import RecruitAgents
from GaussMaster.multiagents.agent_core.agents.actions.subgoal_decomposition import SYSTEM_PROMPT_ZH
from GaussMaster.multiagents.agent_core.agents.actions.tool_operation_actions import ExtractParams
from GaussMaster.multiagents.agent_core.agents.strategy.planner import Planner, PlanReactMode
from GaussMaster.multiagents.agent_core.base.base_agent import BaseAgent
from GaussMaster.multiagents.agent_core.base.memory.message import CollaborateMessage
from GaussMaster.multiagents.agent_core.base.plan.plan import Task, Plan, StageResult
from GaussMaster.multiagents.agent_core.rag.rag import OPSKnowledgeRetrieve
from GaussMaster.multiagents.agent_core.schema import OPSKnowledge
from GaussMaster.multiagents.agent_core.tools import pipeline_tools
from GaussMaster.multiagents.agent_core.utils.exception_helper import stream_exception_catcher
from GaussMaster.multiagents.agent_core.utils.output_parse_util import AgentAction
from GaussMaster.multiagents.agent_core.utils.utils import extract_prompt_context
from GaussMaster.utils.ui_output_util import formatter_title, formatter_str, formatter_progress


class ExpertAgent(BaseAgent):
    """Expert base class"""

    def __init__(self, **data: Any):

        super().__init__(**data)
        self._action_router({RecruitAgents: [AgentSummarize],
                             CrossReflection: [DiagEnd],
                             NotifySummarize: [AgentSummarize]})
        self._set_react_mode("dynamic_react")

    def get_diagnosis_report(self, raw=False) -> List:
        """Obtaining full diagnostic steps"""
        report = []
        n = 1
        for task, plan in self.planners.items():
            if raw:
                # raw content
                report.append(f"任务{n}.分析是否出现{task.goal}")
                report.extend(plan.report.raw_content)
            else:
                # Content that can be output to the front end after formatting
                # Add subtask titles to reports
                report.append(formatter_title(f"任务{n}.分析是否出现" + task.goal, 3))
                report.extend(plan.report.content)
            n += 1
        return report

    async def _generate_task(self, tasks, step=None):
        """ Initialize the task and planner according to the information passed by DBA """
        logging.debug("%s handled: %s", self.name, tasks)
        for name, tool in tasks.items():
            task = Task(goal=name, tool_chain=tool if tool else "")
            # To obtain the knowledge fragment experience of this subtask from the ops knowledge base,
            # then get the step information
            knowledge: List = await OPSKnowledgeRetrieve().search(task.goal, rerank_topk=1)

            # The message from the cross-reflection process will provide a step
            if step:
                knowledge.append(OPSKnowledge(**{"steps": step, "name": name}))

            # Initialize the task planner, each task corresponds to a planner
            planner = Planner(llm=self.llm,
                              plan=Plan(goal=task.goal, knowledge=knowledge),
                              user_requirement=self.goal,
                              mode=PlanReactMode.REACT)
            self.planners.update({task: planner})

    async def _generate_planner(self, msg: CollaborateMessage):
        """ Generate the planner corresponding to this expert
            @Param msg: [goal, {"cluster expert":{"task_name": "tool_name"}, ...}]
                        [task_name, {"thought":, "send_to":, "task":, "step":, "send_from": }]
        """
        content = msg.content[-1]
        if msg.cause_by == RecruitAgents.get_class_name():
            for role, tasks in content.items():
                # Get tasks belonging to this expert
                if role != self.name:
                    continue

                await self._generate_task(tasks)
        else:
            # The tasks received here are cross-reflection tasks.
            if not content:
                # Triggering self-summary and receiving an empty message
                return
            send_from = content.get("send_from")
            task_name = content.get("task")
            step = content.get("step")
            # Check if the received task already exists
            old_tasks = "\n".join([item.goal for item in self.planners])
            if old_tasks:
                system_prompt = f"你是一个任务识别助手，你可以判断新的任务是否与旧任务重复，旧任务如下：\n{old_tasks}"
                user_prompt = (f"请判断任务【{task_name}】是否已存在旧任务集合中，"
                               f"不考虑因果关系下有含义部分重叠关系也认为存在，若存在则输出Y，否则输出N，不要有其他附加文字")

                rsp = await llm_call(user_prompt, self.llm, system_prompt)
                if 'Y' in rsp:
                    # The task already exists
                    logging.info(f"Received a reflection proposal {task_name} from expert {send_from},"
                                 f" but the task already exists, ignoring it.")
                    return
            # Match the pipeline tool to the task and generate a planner
            user_prompt = f"请给任务【{task_name}】匹配一个合适的工具，若匹配到请直接输出工具名，若没有合适的工具则输出None"
            rsp = await llm_call(user_prompt, self.llm, SYSTEM_PROMPT_ZH.format(tools=pipeline_tools.desc))
            if rsp.strip() in pipeline_tools:
                await self._generate_task({task_name: rsp.strip()}, step=step)
            else:
                await self._generate_task({task_name: ""}, step=step)

    async def _expert_observe(self, news: List[CollaborateMessage]):
        """Prepare new messages for processing from the message buffer and other sources."""
        if not news:
            return

        msg = news[-1]
        # Dynamic routing of static actions
        self.set_actions(self.action_router.get(msg.cause_by, {}))
        # Dynamic task generation
        for msg in news:
            if msg.cause_by in [RecruitAgents.get_class_name(), CrossReflection.get_class_name()]:
                await self._generate_planner(msg)

    async def do_phase_task(self) -> CollaborateMessage:
        """Execution phase tasks, a cross-reflection, a self-summary"""
        rsp = CollaborateMessage(content=["No actions taken yet"],
                                 send_from=self.name)
        if not self.ac.news:
            return rsp
        msg = self.ac.news[-1]

        if msg.cause_by == RecruitAgents.get_class_name():
            # Experts summarize and then notify the reporter to make a final summary
            name = self.actions[-1].get_mark(self)
            await self.back_queue.put([formatter_progress(self.name + self.actions[-1].echo_back, name)])
            logging.info(f"{self.name}: to do {self.actions[-1]}({self.actions[-1].goal})")

            rsp = await self.actions[-1].run(self)

            # Generate the expert's front-end echo report to the reporter
            report = self.get_diagnosis_report()
            report.insert(0, formatter_str(rsp.content[-1]))
            report.insert(0, formatter_title("自总结", 3))

            rsp.content[-1] = report

        return rsp

    def _get_useful_record(self, planner: Planner):
        """Recording effective diagnostic process"""
        for stage in planner.plan.stages:
            if not stage.is_finished:
                continue
            if stage.stage_id == '-1':
                planner.report.add(f"子任务小结", level=4, type='title')
                planner.report.add(f"{stage.instruction}")
            else:
                planner.report.add(f"{stage.stage_id}. {stage.instruction}", level=4, type='title')
                planner.report.add(stage.result)
        return planner.report.content

    @stream_exception_catcher
    async def run(self, with_message=None):
        """_observe observes the task set issued by the DBA, generates subtasks, and starts parallel scheduling"""
        if not await self._observe():
            # If there is no new information, suspend and wait
            logging.info(f"{self.name}: no news. waiting.")
            return
        name = self.name
        name = name.replace(' ', '_').upper() + "_INFERENCE"
        await self.back_queue.put([formatter_progress(f"{self.name}子任务推理中...", name)])
        tasks = [self.react(task=task) for task in self.planners if not task.completed]
        await asyncio.gather(*tasks)

        msg = await self.do_phase_task()
        # Reset the next action to be taken.
        self.set_todo(None)
        self.publish_message(msg)
        return msg

    async def _call_tool(self, tool_name: str, params: dict) -> list:
        """Call the tool and get the cached results if the tool has been executed"""
        res = []
        execute_act = ExecuteTool(tool_name=tool_name)

        # The metric name supports extracting multiple
        if "metric" in params or "metric_name" in params:
            key = "metric" if params.get("metric") else "metric_name"
            value = params.get(key)
            if isinstance(value, list):
                for m in value:
                    param = deepcopy(params)
                    param[key] = m
                    new_res = await execute_act.run(self, param)
                    # The pipeline tool returns two values.
                    new_res = new_res[1] if isinstance(new_res, tuple) else new_res
                    res.extend(new_res)
                return res

        res = await execute_act.run(self, params)
        # The pipeline tool returns two values.
        res = res[1] if isinstance(res, tuple) else res
        return res

    async def _process_tool(self, planner: Planner, context: str, tool: str) -> StageResult:
        """Call the tool and get the execution results"""
        current_stage = planner.current_stage
        # used by context
        exp_prompt = f",由于该步骤执行失败，下次步骤规划时stage_id必须使用{current_stage.stage_id}"
        rsp = await ExtractParams(llm=self.llm).run(self,
                                                    current_stage.instruction,
                                                    tool,
                                                    context)

        if isinstance(rsp, AgentAction):
            try:
                output = await self._call_tool(tool, rsp.tool_input)
                logging.debug("%s execution results: %s", tool, output)

                # Optimize prompt to avoid being too long
                content = []
                extract_prompt_context(output, content)

                res = "\n".join(content)
                stage_result = StageResult(result=output, is_success=True)
            except CustomToolException as e:
                # When the tool reports an error, the step fails and is not recorded in the report
                logging.warning(str(e))
                res = str(e)
                stage_result = StageResult(result=str(e) + exp_prompt, is_success=False)
        else:
            # Parameter extraction failure scenario
            logging.warning(f"{rsp.return_values}")
            res = rsp.return_values
            stage_result = StageResult(result=res + exp_prompt, is_success=False)

        # Update memory as a guide for the next update plan
        await planner.working_memory.add_message(
            CollaborateMessage(content=[f"stage_id={current_stage.stage_id}中工具{tool}的执行结果：" + res], role="user")
        )
        return stage_result

    async def _act_on_stage(self, planner: Planner) -> StageResult:
        """Tools to execute this stage"""
        current_stage = planner.current_stage

        context = planner.working_memory.get_messages_content()
        if current_stage.tool and current_stage.tool != GenerateAnswer.get_class_name():
            # The current step has a specified tool, directly extracts parameters, and execute it
            if isinstance(current_stage.tool, str):
                stage_result = await self._process_tool(planner, context, current_stage.tool)
            else:
                # The results of all tools are integrated into one stage_result
                stage_result = StageResult(result=[], is_success=True)
                for tool in current_stage.tool:
                    cur_res: StageResult = await self._process_tool(planner, context, tool)
                    stage_result.result.extend(cur_res.result)
                    stage_result.is_success = stage_result.is_success and cur_res.is_success
        elif current_stage.stage_id != "-1":
            # There is no matching tool for this step. In this case, a large model can be used to draw conclusions.
            logging.info(f"Step[{current_stage.instruction}]No matching tool")

            rsp = await GenerateAnswer(llm=self.llm).run(context, current_stage.instruction)

            await planner.working_memory.add_message(CollaborateMessage(content=[f"{rsp}"],
                                                                        role="user"))
            stage_result = StageResult(result=f"{rsp}", is_success=True)
        else:
            # The ending scene with stage -1
            stage_result = StageResult(result=f"{current_stage.instruction}", is_success=True)

        return stage_result