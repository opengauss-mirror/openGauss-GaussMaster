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

import ast
import json
import logging
import re
from typing import Union, NamedTuple, Any


class AgentAction(NamedTuple):
    """Agent's action to take."""

    tool: str
    tool_input: dict
    log: str


class AgentFinish(NamedTuple):
    """Agent's return value."""

    return_values: Any
    log: str

    def __str__(self):
        return self.return_values


class AgentExcept(NamedTuple):
    """Agent's return value."""

    return_values: str
    log: str

    def __str__(self):
        return self.return_values + '\n' + self.log


def clean_string(input_str):
    processed_str = re.sub(r'\\n|\n', ' ', input_str)
    processed_str = re.sub(r' +', ' ', processed_str)
    processed_str = processed_str.strip()
    return processed_str


def parse_str_to_dict(match_result):
    s = clean_string(match_result.group(0).strip())

    try:
        return ast.literal_eval(s)
    except (SyntaxError, ValueError):
        try:
            return json.loads(s.replace("'", '"'))
        except json.JSONDecodeError:
            try:
                cleaned = s.replace(r"\'", r"__ESCAPED_SINGLE_QUOTE__")
                cleaned = cleaned.replace("'", '"')
                cleaned = cleaned.replace(r"__ESCAPED_SINGLE_QUOTE__", r"\'")

                cleaned = cleaned.replace(r'\"', r'__ESCAPED_DOUBLE_QUOTE__')
                cleaned = cleaned.replace('"', "'")
                cleaned = cleaned.replace(r'__ESCAPED_DOUBLE_QUOTE__', r'\"')

                return ast.literal_eval(cleaned)
            except (SyntaxError, ValueError) as e:
                raise ValueError(f"The string cannot be parsed into a dictionary: {e}") from e


def generate_json(raw_string):
    """extract json from raw string"""
    stack = []
    result = []
    for c in raw_string:
        result.append(c)
        if c == '{':
            stack.append(c)
        elif c == '}':
            if stack:
                stack.pop()
            else:
                result.pop()
    result.extend('}' * len(stack))
    return ''.join(result)


# Custom parsing class
class CustomOutputParser:
    action_value = ''

    @classmethod
    def parse_json(cls, output) -> Union[Any, AgentExcept]:
        try:
            match = re.search(r"({.*})", output, re.DOTALL)
            if match:
                response = parse_str_to_dict(match)
                return AgentFinish(response, output)
            else:
                return AgentExcept(f"Parsing error, not in the specified format", output)
        except Exception as e:
            return AgentExcept(str(e), output)

    @staticmethod
    def parse_action(output: str) -> Union[AgentAction, AgentFinish, AgentExcept]:
        """transfer llm output to AgentAction or AgentFinish"""
        try:
            match = re.search(r"({.*})", output, re.DOTALL)
            if match:
                response = parse_str_to_dict(match)
            else:
                return AgentExcept(f"Parsing error, not in the specified format", output)
            action_value = response.get("action")
            action_input_value = response.get("action_input")
            if action_value == "Final Answer":
                return AgentFinish(action_input_value, output)
            elif action_value == "Action":
                return AgentAction(action_value, action_input_value, output)
            else:
                return AgentExcept(f"Parsing error, not in the specified format", output)
        except Exception as e:
            return AgentExcept(str(e), output)

    @staticmethod
    def parse_tool_name(output: str) -> Union[AgentAction, AgentFinish]:
        """parse llm output to get tool_name"""
        try:
            match = re.search(r"({.*})", output, re.DOTALL)
            if match:
                response = parse_str_to_dict(match)
            else:
                return AgentFinish('ParseError', output)
            if 'tool_name' in response:
                return AgentAction(response['tool_name'], {}, output)
            if 'answer' in response:
                return AgentFinish(response['answer'], output)
            return AgentFinish('ParseError', output)
        except Exception:
            return AgentFinish('ParseError', output)

    @staticmethod
    def parse_params(output: str):
        """parse llm output to get tool params"""
        try:
            match = re.search(r"({.*})", output, re.DOTALL)
            if match:
                response = parse_str_to_dict(match)
                return response, True
            return {}, False
        except Exception:
            return {}, False

    @staticmethod
    def parse_code(output: str) -> Union[AgentAction, AgentFinish, AgentExcept]:
        pattern = rf"```.*?\s+(.*?)```"
        match = re.search(pattern, output, re.DOTALL)
        if match:
            code = match.group(1)
        else:
            logging.error(f"{pattern} not match following text:")
            logging.error(output)
            return AgentExcept(f"Parsing error, not in the specified format", output)
        return AgentFinish(code, output)


output_parser = CustomOutputParser()