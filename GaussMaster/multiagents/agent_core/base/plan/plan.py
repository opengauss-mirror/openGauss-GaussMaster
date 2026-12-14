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
import logging
from typing import Union, List, Dict

from pydantic import BaseModel, Field

from GaussMaster.multiagents.agent_core.schema import OPSKnowledge


class Task(BaseModel):
    goal: str = ""
    tool_chain: Union[str, list] = ""
    completed: bool = False

    __hash__ = object.__hash__


class StageResult(BaseModel):
    """Cache the results of each stage"""

    code: str = ""
    result: Union[list, str]  # Also supports cache front-end echo format
    is_success: bool


class Stage(BaseModel):
    stage_id: str = ""
    dependent_stage_ids: List[str] = []
    instruction: str = ""  # stage name
    tool: Union[list, str] = ""  # tool name
    code: str = ""
    result: Union[list, str] = ""
    is_success: bool = False
    is_finished: bool = False  # Indicates whether the current step is completed

    def reset(self):
        """reset stage result"""
        self.code = ""
        self.result = ""
        self.is_success = False
        self.is_finished = False

    def update_stage_result(self, stage_result: StageResult):
        """update stage result"""
        self.code = stage_result.code
        self.result = stage_result.result
        self.is_success = stage_result.is_success


class Plan(BaseModel):
    goal: str
    knowledge: List[OPSKnowledge] = Field(default=[])  # Storage ops experience
    stages: List[Stage] = []  # Only record the stage, which will be used to generate the knowledge graph later?
    stage_map: Dict[str, Stage] = {}  # for quick access to tasks by ID
    current_stage_id: str = ""

    @staticmethod
    def _topological_sort(stages: List[Stage]):
        stage_mapping = {stage.stage_id: stage for stage in stages}
        dependencies = {stage.stage_id: set(stage.dependent_stage_ids) for stage in stages}
        sorted_stages = []
        visited_tags = set()

        def visit(s_id):
            if s_id in visited_tags:
                return
            visited_tags.add(s_id)
            for dependent_id in dependencies.get(s_id, []):
                visit(dependent_id)
            sorted_stages.append(stage_mapping[s_id])

        for stage in stages:
            # Make sure the dependent stage id is added first
            visit(stage.stage_id)

        return sorted_stages

    def reset_task(self, stage_id: str):
        """
        Clear result of the stage based on stage_id, and set the stage as unfinished.
        """
        if stage_id in self.stage_map:
            task = self.stage_map[stage_id]
            task.reset()

    def replace_stage(self, new_stage: Stage):
        """
        Replace an existing stage with the new stage based on stage_id, and reset all stages depending on it.
        """
        if new_stage.stage_id not in self.stage_map:
            return
        self.stage_map[new_stage.stage_id] = new_stage
        for i, stage in enumerate(self.stages):
            if stage.stage_id == new_stage.stage_id:
                self.stages[i] = new_stage
                break

        # After replacing a new stage, all stages that depend on this stage need to be reset
        for stage in self.stages:
            if new_stage.stage_id in stage.dependent_stage_ids:
                self.reset_task(stage.stage_id)

        self._update_current_stage()

    def append_stage(self, new_stage: Stage):
        """Add a new stage"""
        if self.has_stage_id(new_stage.stage_id):
            logging.debug("Stage already in current plan, use replace_stage instead")
            return
        if not all([self.has_stage_id(require_id) for require_id in new_stage.dependent_stage_ids]):
            logging.debug("New stage has unknown dependencies")
            return

        self.stages.append(new_stage)
        self.stage_map[new_stage.stage_id] = new_stage
        self._update_current_stage()

    def add_stages(self, stages):
        """
        Merge the newly generated plan with the existing plan
        """
        if not stages:
            return

        # Perform topological sorting on the new tasks to ensure the correct order of dependencies.
        sorted_stages = self._topological_sort(stages)

        if self.stages:
            #  Find the length of the common prefix
            prefix_count = 0
            for old_stage, new_stage in zip(self.stages, sorted_stages):
                if old_stage.stage_id != new_stage.stage_id or old_stage.instruction != new_stage.instruction:
                    break
                prefix_count += 1

            # Combine the common prefix with the reset of the new stages
            final_stages = self.stages[:prefix_count] + sorted_stages[prefix_count:]
            self.stages = final_stages

        else:
            # If there is no existing stages, make the new stages the current stages
            self.stages = sorted_stages

        # Set the first value in the list as the current stage
        self._update_current_stage()
        self.stage_map = {stage.stage_id: stage for stage in self.stages}

    def has_stage_id(self, stage_id: str) -> bool:
        """Determine whether the stage id already exists"""
        return stage_id in self.stage_map if stage_id else True

    def _update_current_stage(self):
        """Set the current stage id to the first unfinished stage"""
        current_stage_id = ""
        for stage in self.stages:
            if not stage.is_finished:
                current_stage_id = stage.stage_id
                break
        self.current_stage_id = current_stage_id

    @property
    def current_stage(self) -> Stage:
        """Return to current stage"""
        return self.stage_map.get(self.current_stage_id, None)

    def finish_current_stage(self):
        """Set the current stage status to complete and update the next stage"""
        if self.current_stage_id:
            self.current_stage.is_finished = True
            self._update_current_stage()  # set to next stage

    def get_finished_stages(self) -> List[Stage]:
        """Get the completion status of all stages"""
        return [stage for stage in self.stages if stage.is_finished]