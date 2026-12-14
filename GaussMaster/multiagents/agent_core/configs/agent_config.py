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
from enum import Enum


class DiagnosisTeam(Enum):
    DBA = 'DBA'
    HardwareExpert = 'hardware expert'
    BusinessExpert = 'business expert'
    StorageExpert = 'storage expert'
    ClusterExpert = 'cluster expert'
    SecurityExpert = 'security expert'
    ResourceExpert = 'resource expert'
    ComponentExpert = 'component expert'
    Reporter = 'reporter'
    Dispatcher = 'dispatcher'

    @classmethod
    def values(cls):
        return {member.value for member in cls}

    @classmethod
    def experts(cls):
        return {cls.BusinessExpert.value,
                cls.HardwareExpert.value,
                cls.StorageExpert.value,
                cls.ClusterExpert.value,
                cls.ComponentExpert.value,
                cls.ResourceExpert.value,
                cls.SecurityExpert.value,
                cls.Dispatcher.value}