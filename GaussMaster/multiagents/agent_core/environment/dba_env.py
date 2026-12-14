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

from pydantic import ConfigDict, Field

from GaussMaster.multiagents.agent_core.agents.expert_group import ROLES_MAPPING
from GaussMaster.multiagents.agent_core.base.base_agent import BaseAgent
from GaussMaster.multiagents.agent_core.base.base_env import Environment


class DBAEnvironment(Environment):
    """
    DBA Environment, hosting a batch of expert roles,
    roles can publish messages to the DBA environment, and can be observed by other roles
    """
    model_config = ConfigDict(arbitrary_types_allowed=True)
    shared_buffer: dict = Field(default={})  # Sharing tool call results
    group: dict = Field(default=ROLES_MAPPING)  # Record the information of experts in the recruited team
    buffer_lock: asyncio.Lock = Field(default_factory=asyncio.Lock, exclude=True)