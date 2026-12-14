# Copyright (c) 2025 Huawei Technologies Co., Ltd.
# openGauss-GaussMaster is licensed under Mulan PSL v2.
# You can use this software according to the terms and conditions of the Mulan PSL v2.
# You may obtain a copy of Mulan PSL v2 at:
#          http://license.coscl.org.cn/MulanPSL2
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND,
# EITHER EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT,
# MERCHANTABILITY OR FIT FOR A PARTICULAR PURPOSE.
# See the Mulan PSL v2 for more details.

from GaussMaster import global_vars
from GaussMaster.common.plugins.registry import Registry

llm_registry = Registry()

from .Pangu import Pangu
from .Chatglm import Chatglm
from .Baichuan import Baichuan
from .Llama import Llama3
from .pangu_cloud import PanguCloud
from .OpenAICompatible import OpenAICompatible
from .Qwen import Qwen


def instantiate_llm(model_name: str):
    """instantiate a llm object"""
    llm_config = global_vars.llm_config
    # 初始化llm
    model_params = llm_config.get('online_llm').get(model_name, None)
    if not model_params:
        raise ValueError(f"The model {model_name} is not registered.")

    from GaussMaster.llms.model_utils import resolve_model_backend, resolve_api_key, resolve_remote_model_name
    model_type = resolve_model_backend(model_params)
    api_url = model_params.get('api_url')
    api_key = resolve_api_key(model_params)
    remote_model_name = resolve_remote_model_name(model_name, model_params)
    request_defaults = model_params.get('request_defaults') or model_params.get('recommended_config') or {}
    llm_cls = llm_registry.get(model_type)
    if not llm_cls:
        raise ValueError(f"The model backend {model_type} is not registered.")
    if model_type == 'OpenAICompatible':
        llm = llm_cls(remote_model_name, api_url, api_key=api_key, request_defaults=request_defaults)
    elif model_type == 'Qwen':
        llm = llm_cls(remote_model_name, api_url)
    else:
        llm = llm_cls(remote_model_name, api_url, api_key=api_key)
    return llm

