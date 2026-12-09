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
import queue

from GaussMaster import global_vars
from GaussMaster.common.configs.kb_config import OPS_KB_TABLE_CONFIG
from GaussMaster.common.metadatabase.utils import get_vector_db
from GaussMaster.multiagents.agent_core.base.action import Action
from GaussMaster.multiagents.agent_core.tools import pipeline_tools
from GaussMaster.multiagents.agent_core.utils.output_parse_util import AgentFinish
from GaussMaster.utils.ui_output_util import formatter_table, formatter_str


class ExperienceRetrieval(Action):
    name: str = "ExperienceRetrieval"
    goal: str = "复用检索到的已有经验"

    @staticmethod
    def get_reasons(tools):
        # Get supported reasons
        reasons = []
        step_queue = queue.Queue()
        step_queue.put(tools)
        while not step_queue.empty():
            tool = step_queue.get()
            tool_name = tool["name"]
            reasons.append(pipeline_tools.get_spec_desc(tool_name))
            if isinstance(tool.get("anyway"), dict):
                step_queue.put(tool.get("anyway"))

            if isinstance(tool.get("no"), dict):
                step_queue.put(tool.get("no"))

            if isinstance(tool.get("yes"), dict):
                step_queue.put(tool.get("yes"))

        return reasons

    async def run(self, *args, **kwargs):
        """Get the matching fault tree from the knowledge graph"""
        goal = kwargs.get("goal")
        op_kb = get_vector_db(vector_config=OPS_KB_TABLE_CONFIG.get("CASE_OP"))
        case = await op_kb.search_vector(
            goal, 1,
            distance=global_vars.configs.get('VECTOR', 'l2_distance_threshold')
        )
        header = ["异常", "原因"]
        reason = []
        if case:
            tools = case[0][op_kb.cols.index('steps') + 1]
            tools = json.loads(tools)
            reason = self.get_reasons(tools)
            display = json.dumps(formatter_table(header, [(goal, ";".join(reason))]), ensure_ascii=False)
        else:
            display = formatter_str("未检索到任何经验")

        return AgentFinish(reason, display)