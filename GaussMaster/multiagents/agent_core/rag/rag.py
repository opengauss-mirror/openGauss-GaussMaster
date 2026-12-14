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

import copy
import json
from typing import List, Dict

from pydantic import BaseModel, ConfigDict, field_validator
from psycopg2 import sql as psql

from GaussMaster import global_vars
from GaussMaster.common.configs import kb_config
from GaussMaster.common.metadatabase.utils import get_vector_db
from GaussMaster.multiagents.agent_core.schema import OPSKnowledge
from GaussMaster.utils.retriever_util import BaseRetriever


class Retrieve(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    table_config: Dict

    @field_validator('table_config')
    @classmethod
    def check_config(cls, v: Dict):
        """Verify table config"""
        if not v.get("vector_field"):
            raise ValueError("Field vector_field is missing")
        if not v.get("table_name"):
            raise ValueError("Field table_name is missing")
        if not v.get("text_field"):
            raise ValueError("Field text_field is missing")
        return v

    @property
    def vector_field(self):
        """Vector search field"""
        return self.table_config.get("vector_field")[0]

    @property
    def text_field(self):
        """Get table field list"""
        return self.table_config.get('text_field')

    def vector_db(self):
        """Get vector db"""
        vector_db = get_vector_db(vector_config=self.table_config)
        return vector_db

    async def search(self, question: str, vector_topk=6, text_topk=6, rerank_topk=3, constraints=""):
        """Subclasses can rewrite this function based on business"""
        return await self.raw_search(question, vector_topk, text_topk, rerank_topk, constraints=constraints)

    async def raw_search(self, question: str, vector_topk=6, text_topk=6, rerank_topk=3, constraints=""):
        """Hybrid search"""
        vector_db = self.vector_db()
        if not vector_db:
            return [], []
        retriever = BaseRetriever(vector_db, global_vars.reranker_model)
        vector_result = await retriever.search_vector_result_gaussdb(question, vector_topk, constraints=constraints)
        text_result = retriever.search_text_result_gaussdb(question, text_topk, constraints=constraints)

        reranker_scores, reranker_result = await retriever.reranker_search_result(
            question, vector_result, text_result, rerank_topk, self.vector_field)
        return reranker_scores, reranker_result


class QARetrieve(Retrieve):
    """Searching the QA Knowledge Base"""
    def __init__(self, table_name=None):
        table_config = copy.deepcopy(kb_config.KT_TABLE_CONFIG)
        if table_name is None:
            table_config["table_name"] = kb_config.KT_TABLE_NAME + "_" + global_vars.LANGUAGE
        else:
            table_config["table_name"] = table_name
        super().__init__(table_config=table_config)


class OPSKnowledgeRetrieve(Retrieve):
    """Search OPS Knowledge Base"""

    def __init__(self):
        table_config = copy.deepcopy(kb_config.OPS_KB_TABLE_CONFIG.get("OPS_Knowledge"))
        super().__init__(table_config=table_config)

    async def search(self, question: str, vector_topk=6, text_topk=6, rerank_topk=3,
                     constraints="", reason=False, match_score=-12) -> List[OPSKnowledge]:
        """Use hybrid retrieval to match relevant knowledge"""
        constraints = psql.SQL("reasons is not NULL") if reason else psql.SQL("reasons is NULL")
        raw_res = await self.raw_search(question, vector_topk, text_topk, rerank_topk, constraints)
        res = []

        def update_data(data_dict, content_list):
            for index, column in enumerate(self.text_field):
                if content_list[index]:
                    if column == "reasons":
                        data_dict[column] = list(json.loads(content_list[index]).keys())
                    else:
                        data_dict[column] = content_list[index]

        for score, content in zip(raw_res[0], raw_res[1]):
            # Here we need to ensure that the retrieved information is strongly relevant to the question
            if score < match_score:
                break

            content = list(content[:len(self.text_field)])
            data = {}
            update_data(data, content)

            # Filter by whether you are searching for a list of reasons or steps
            if self.filter_by_whether(content, reason):
                continue

            # Generate knowledge object
            knowledge = OPSKnowledge(**data)
            res.append(knowledge)

        return res

    def filter_by_whether(self, content, reason):
        reason_index = self.text_field.index("reasons")
        step_index = self.text_field.index("steps")
        ignore = not content[reason_index] if reason else not content[step_index]
        return ignore


class ToolRetrieve(Retrieve):
    """To be expanded"""
    pass