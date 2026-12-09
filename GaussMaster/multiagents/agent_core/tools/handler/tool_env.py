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
"""LLM inferencing Context"""

from enum import Enum

from GaussMaster.llms.base.BaseLLM import BaseLLM


class ChainStrategy(Enum):
    """The strategy for chaining handler."""

    ToolSelection = 'tool_selection'
    ParamChecker = 'param_checker'
    ParamValidator = 'param_validator'
    InferenceParam = 'inference_param'


class FinishReason(Enum):
    """the finish reason of current dialog"""

    NeedParam = 'need_param'
    ToolCall = 'tool_call'
    TooManyTimes = 'too_many_times'
    Unsupported = 'unsupported'


class ToolEnvironment:
    """
    LLM inferencing Context
    """

    _user_id: str = None
    _session_id: str = None
    _question: str = None
    _history_len: int = None
    _history: list = None
    _strategy: Enum = None
    _target_tool: dict = None
    _function_call: dict = None
    _response: str = None
    _times: int = None
    _llm: BaseLLM = None
    _function_result = None

    def __init__(self, user_id: str, session_id: str, question: str, history_len: int):
        self._question = question
        self._user_id = user_id
        self._session_id = session_id
        self._history_len = history_len

    @property
    def user_id(self):
        """get user_id"""
        return self._user_id

    @property
    def session_id(self):
        """get session_id"""
        return self._session_id

    @property
    def question(self):
        """get question"""
        return self._question

    @question.setter
    def question(self, value: str):
        """question setter"""
        if not isinstance(value, str):
            raise ValueError("The type of question must be str.")
        self._question = value

    @property
    def history_len(self):
        """get history_len"""
        return self._history_len

    @property
    def history(self):
        """get history"""
        return self._history

    @history.setter
    def history(self, value: list):
        """history setter"""
        if not isinstance(value, list):
            raise ValueError("The type of history must be list.")
        self._history = value

    @property
    def strategy(self):
        """get strategy"""
        return self._strategy

    @strategy.setter
    def strategy(self, value: Enum):
        """strategy setter"""
        if value and not isinstance(value, Enum):
            raise ValueError("The type of strategy must be Enum.")
        if value and value not in ChainStrategy:
            raise ValueError("The type of strategy must be ChainStrategy.")
        self._strategy = value

    @property
    def target_tool(self):
        """get target_tool"""
        return self._target_tool

    @target_tool.setter
    def target_tool(self, value: dict):
        """target_tool setter"""
        if not isinstance(value, dict):
            raise ValueError("The type of target_tool must be dict.")
        if 'tool_name' not in value:
            raise ValueError("The target_tool dict must have the tool_name key.")
        self._target_tool = value

    @property
    def function_call(self):
        """get function_call"""
        return self._function_call

    @function_call.setter
    def function_call(self, value: dict):
        """function_call setter"""
        if not isinstance(value, dict):
            raise ValueError("The type of function_call must be dict.")
        self._function_call = value

    @property
    def response(self):
        """get response"""
        return self._response

    @response.setter
    def response(self, value):
        """response setter"""
        if not isinstance(value, str):
            raise ValueError("The type of response must be dict.")
        self._response = value

    @property
    def times(self):
        """get times"""
        return self._times

    @times.setter
    def times(self, value):
        """set times"""
        if not isinstance(value, int):
            raise ValueError("The type of times must be integer.")
        self._times = value

    @property
    def llm(self):
        """get llm"""
        return self._llm

    @llm.setter
    def llm(self, value):
        """set llm"""
        self._llm = value

    @property
    def function_result(self):
        """get function_result"""
        return self._function_result

    @function_result.setter
    def function_result(self, value):
        """set function_result"""
        if not isinstance(value, dict):
            raise ValueError("The type of function_result must be dict.")
        self._function_result = value

    def clear(self):
        """clear environment"""
        self._question = None
        self._strategy = None
        self._target_tool = None
        self._function_call = None
        self._response = None
        self._function_result = None