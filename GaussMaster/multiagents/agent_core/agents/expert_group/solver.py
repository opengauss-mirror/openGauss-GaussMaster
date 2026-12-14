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
from typing import ClassVar
from GaussMaster.multiagents.agent_core.agents.expert_group.expert_agent import ExpertAgent
from GaussMaster.multiagents.agent_core.base.base_agent import BaseAgent
from GaussMaster.multiagents.agent_core.base.base_env import Environment
from GaussMaster.multiagents.config.dbmind_config import METRICS


class HardwareExpert(ExpertAgent):
    """Hardware Expert"""
    name: str = 'hardware expert'
    desc: str = '你是一个硬件专家，你可以诊断服务器上相关硬件是否损坏，如网络驱动、磁盘坏道、电源等故障'
    metrics: ClassVar[dict] = {**METRICS.get('hardware expert'), **METRICS.get('resource expert')}
    pass


class ResourceExpert(ExpertAgent):
    """Resource Expert"""
    name: str = 'resource expert'
    desc: str = '你是一个资源专家，你可以诊断操作系统资源瓶颈问题，如网络延迟丢包、CPU使用率、磁盘IO时延迟、内存等资源，监控利用率，定位资源瓶颈根因'
    metrics: ClassVar[dict] = METRICS.get('resource expert')
    pass


class StorageExpert(ExpertAgent):
    """Storage Expert"""
    name: str = 'storage expert'
    desc: str = '你是一个存储专家，你可以诊断磁盘使用率、xlog、句柄泄露、复制槽、归档槽等存储资源，定位存储资源瓶颈根因'
    metrics: ClassVar[dict] = {**METRICS.get('storage expert'), **METRICS.get('resource expert')}
    pass


class ComponentExpert(ExpertAgent):
    """Component Expert"""
    name: str = 'component expert'
    desc: str = '你是一个数据库组件专家，你可以诊断一切关于数据库内部的问题，如关于慢SQL、CPU耗时较多的业务SQL、事务、连接池、线程池、计划等相关问题，并定位根因'
    metrics: ClassVar[dict] = {**METRICS.get('component expert'), **METRICS.get('resource expert')}
    pass


class ClusterExpert(ExpertAgent):
    """Cluster Expert"""
    name: str = 'cluster expert'
    desc: str = '你是一个集群专家，你可以诊断一切关于数据库集群问题，如数据库配置不优、CN/DN节点状态异常、心跳超时、reload命令等相关问题，并定位根因'
    metrics: ClassVar[dict] = {**METRICS.get('cluster expert'), **METRICS.get('resource expert')}
    pass


class BusinessExpert(ExpertAgent):
    """Business Expert"""
    name: str = 'business expert'
    desc: str = '你是一个业务专家，你可以诊断上层业务应用出现的故障问题，如业务应用侧资源瓶颈、网络异常、业务压力、连接数等相关问题，并定位根因'
    metrics: ClassVar[dict] = {**METRICS.get('business expert'), **METRICS.get('resource expert'), **METRICS.get('component expert')}
    pass


class SecurityExpert(ExpertAgent):
    """Security Expert"""
    name: str = 'security expert'
    desc: str = '你是一个安全专家，你可以诊断数据库出现的安全问题，如恶意攻击、暴力登录等相关问题，并定位根因'
    metrics: ClassVar[dict] = {**METRICS.get('security expert'), **METRICS.get('resource expert')}
    pass