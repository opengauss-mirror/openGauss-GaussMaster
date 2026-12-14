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
from GaussMaster.multiagents.agent_core.base.action import Action
from GaussMaster.multiagents.agent_core.utils.output_parse_util import AgentFinish


class HandOver(Action):
    name: str = "HandOver"
    goal: str = ""

    async def run(self, *args, **kwargs):
        """Temporary class"""
        return AgentFinish({"dispatcher": {}}, "")