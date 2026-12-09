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

from typing import Any

from GaussMaster.multiagents.agent_core.agents.expert_group.DBA import DBA
from GaussMaster.multiagents.agent_core.base.base_agent import BaseAgent
from GaussMaster.multiagents.agent_core.base.base_env import Environment
from GaussMaster.multiagents.agent_core.agents.expert_group.reporter import Reporter
from GaussMaster.multiagents.agent_core.base.team import Team
from GaussMaster.multiagents.agent_core.environment.dba_env import DBAEnvironment


class DBATeam(Team):
    """
    DBATeam: It is formed by simulating a real DBA team, which consists of DBA and one or more expert roles,
    and is responsible for root cause diagnosis after a database system failure occurs.
    """
    name: str = "DBATeam"

    def __init__(self, **kwargs: Any):
        super().__init__(**kwargs)
        self.env = DBAEnvironment()
        self.hire([DBA(**kwargs), Reporter(**kwargs)])