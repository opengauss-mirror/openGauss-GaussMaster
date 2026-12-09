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

from pydantic import Field
from pydantic import BaseModel

from GaussMaster.utils.ui_output_util import formatter_title, formatter_str


class Report(BaseModel):
    """Report data processing"""
    content: list = Field(default=[])  # Store formatted reports
    raw_content: list = Field(default=[])  # Stores native text, cannot be presented to users as output

    def add(self, content, **kwargs):
        self.raw_content.append(content)
        if kwargs.get('type') == 'title':
            self.content.append(formatter_title(content, kwargs.get('level')))
        elif isinstance(content, str):
            self.content.append(formatter_str(content))
        elif isinstance(content, list):
            self.content.extend(content)
        else:
            self.content.append(content)


class OPSKnowledge(BaseModel):
    """Structuring of experience fragments"""
    name: str
    uuid: str = Field(default="", exclude=True)
    ds_id: list = Field(default=[], exclude=True)
    source: str = Field(default="", exclude=True)  # native or user
    steps: str = Field(default="")
    metrics: list = Field(default=[], exclude=True)
    reasons: list = Field(default=[], exclude=True)