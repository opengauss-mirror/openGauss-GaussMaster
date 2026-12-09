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
import heapq
from collections import defaultdict
from typing import Any


def convert_to_string(v: Any) -> str:
    """Returns the class name or class name of the object, or 'v' if it's a string."""
    if not callable(v):
        return f"{type(v).__module__}.{type(v).__name__}"
    elif isinstance(v, str):
        return v
    else:
        return f"{v.__module__}.{v.__name__}"


def append_data(record, data):
    """File tuple"""
    if not data:
        return
    if len(str(record)) + len(str(data)) > 5000:
        return
    record.append(data)


def append_table(content, data):
    """Fill table data into prompt"""
    headers = data['content']['headers']
    rows = data['content']['rows']
    unique_sql = defaultdict(int)
    count = 0
    for index, row in enumerate(rows):
        row_data = dict(zip(headers, row))
        if {'query', 'query_id'}.issubset(set(headers)):
            sql = row_data.get('query')
            unique_sql[sql] += 1
            is_end = (index == len(rows) - 1) or count >= 4
            if is_end:
                # Get the SQL executed most times
                top3 = dict(heapq.nlargest(3, unique_sql.items(), key=lambda x: x[1]))
                sqls = [k for k, v in top3.items() if v > 1]
                append_data(content, f"并发现以下SQL重复执行：{sqls}" if sqls else "")
            if unique_sql[sql] > 1:
                # Repeating SQL Aggregation
                continue
        append_data(content, f"{row_data};")
        count += 1
        if count >= 5:
            break


def extract_prompt_context(process, content):
    """Extract diagnostic content from structured data for large model reasoning context"""

    for item in process:
        if isinstance(item, list):
            extract_prompt_context(item, content)
        elif isinstance(item, dict):
            if item.get('type') == 'str':
                append_data(content, item.get('content'))
            elif item.get('type') in ['graph']:
                append_data(content, '图表略')
            elif item.get('type') in ['table']:
                append_table(content, item)
            elif item.get('type') == 'title':
                append_data(content, item.get('content'))
            elif item.get("type") == 'html':
                append_data(content, '本次工具返回数据为html，若提供的工具中没有分析html的工具，'
                                     '下一步则结束本次任务，GenerateAnswer工具不支持分析html')
            else:
                pass
        elif isinstance(item, str):
            append_data(content, item)