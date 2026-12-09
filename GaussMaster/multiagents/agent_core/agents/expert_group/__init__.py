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

from GaussMaster.multiagents.agent_core.agents.expert_group.dispatcher import Dispatcher
from GaussMaster.multiagents.agent_core.agents.expert_group.solver import (HardwareExpert, ResourceExpert,
                                                                           StorageExpert,
                                                                           ComponentExpert,
                                                                           ClusterExpert,
                                                                           BusinessExpert,
                                                                           SecurityExpert)
from GaussMaster.multiagents.agent_core.configs.agent_config import DiagnosisTeam

# 创建agent roles映射字典
ROLES_MAPPING = {
    DiagnosisTeam.HardwareExpert.value: HardwareExpert,
    DiagnosisTeam.ResourceExpert.value: ResourceExpert,
    DiagnosisTeam.StorageExpert.value: StorageExpert,
    DiagnosisTeam.ComponentExpert.value: ComponentExpert,
    DiagnosisTeam.ClusterExpert.value: ClusterExpert,
    DiagnosisTeam.BusinessExpert.value: BusinessExpert,
    DiagnosisTeam.SecurityExpert.value: SecurityExpert,
    DiagnosisTeam.Dispatcher.value: Dispatcher
}