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

import json
import logging
import math
import re
from datetime import datetime, timedelta
from statistics import mean
from urllib.parse import urljoin

from GaussMaster import global_vars
from GaussMaster.common.exceptions import CustomToolException
from GaussMaster.common.http.dbmind_request import dbmind_request
from GaussMaster.common.plugins.param import Param
from GaussMaster.common.utils.base import validate_return_format2, adjust_timezone, string_to_dict
from GaussMaster.common.utils.checking import INSTANCE_PATTERN
from GaussMaster.multiagents.config.dbmind_config import (
    SCENARIO_MAP,
    REASON_TRANSLATION,
    METRIC_TRANSLATION, FEATURE_MAP
)
from GaussMaster.multiagents.tools import pipeline_tools
from GaussMaster.multiagents.tools.dbmind_interface import (
    knob_recommendation_details,
    generate_metric_diagnosis_output,
    get_knob_warning,
    get_metric_by_instance_or_labels,
    metric_diagnosis_raw,
    metric_diagnosis_insight,
    slow_sql_rca,
    status_overview, get_instance_status, workload_collection_call, get_dbmind_from_context, get_sequence,
    get_db_device, get_metric_anomaly
)
from GaussMaster.multiagents.tools.utils import transfer_date_2_timestamp, get_data_source_flag, \
    generate_title
from GaussMaster.server.web.context_manager import current_instance
from GaussMaster.utils.ui_output_util import (
    formatter_str,
    formatter_graph,
    formatter_table,
    formatter_title, down_sampling
)


@pipeline_tools(
    name="get_cluster_diagnosis",
    description="检查日志信息获取集群异常根因",
    params=[
        Param(name="instance", description="需要诊断的实例的ip地址", param_type="str"),
        Param(name="start_time", description="诊断时间, 格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="cluster_feature", description="集群故障根因", param_type="str")
    ]
)
@validate_return_format2
def get_cluster_diagnosis(start_time: str = None, instance: str = None, cluster_feature: str = None):
    """diagnose cluster status """
    target = [formatter_str({
        'zh': '\na. 获取当前数据库概览信息：',
        'en': '\na. Get an overview of the current instance: '
    })]
    result_status_overview = status_overview()
    target.extend(result_status_overview)

    target.append(formatter_str({
        'zh': '\nb. 获取当前数据库实例状态：',
        'en': '\nb. Check the status of current instance: '
    }))
    status_result = get_instance_status()
    target.extend(status_result)

    target.append(formatter_str({
        'zh': f'\nc. 诊断{start_time}时{instance}实例异常的根因：',
        'en': f'\nc. Diagnose the root cause of cluster anomalies at {start_time}: '
    }))

    abnormal_feature = []
    try:
        json.loads(cluster_feature)
    except Exception as e:
        logging.warning("cluster_feature parsing error.")
        raise e
    for feature_name, n in json.loads(cluster_feature).items():
        if n == 0:
            continue

        if global_vars.LANGUAGE == "zh":
            abnormal_feature.append(FEATURE_MAP.get(feature_name, feature_name))
        else:
            abnormal_feature.append(feature_name)

    target.append(formatter_str({
        "zh": f"集群发生的异常包括{', '.join(abnormal_feature)}. ",
        "en": f"Related feature: {', '.join(abnormal_feature)}. "
    }, color='red'))

    return False, target


def rca_sql(slow_sql_list, index, target, is_history):
    """slow sql rca"""
    for item in slow_sql_list:
        if item.get("type") != "table":
            continue
        # 对每条慢sql进行诊断
        target.append(formatter_str({
            "zh": f"{chr(index)}. 对前5条慢sql进行根因诊断：",
            "en": f"diagnose the root cause of the top 5 slow sql:"
        }))
        index += 1
        unique_sqls = []
        for sql in item["content"]["rows"][:5]:
            if is_history:
                raw_sql = dict(zip(item["content"]["headers"], sql))
                raw_sql.pop("user_name")
                raw_sql.pop("application_name")
                raw_sql.pop("unique_query_id")
                start_time = raw_sql.get('start_time')[:19]
                finish_time = raw_sql.get('finish_time')[:19]
                from_time, to_time = transfer_date_2_timestamp(start_time, finish_time)
                raw_sql['start_time'] = from_time
                raw_sql['finish_time'] = to_time
                raw_sql.pop("duration")
                raw_sql.pop('db_time')
                query = raw_sql.pop("query")
                raw_sql.update({'debug_query_id': raw_sql.pop("query_id")})
                schema_name = raw_sql.pop('schema_name')
                schema_name = schema_name.split(',')[-1].strip() if ',' in schema_name else schema_name
                raw_sql.update({'schema_name': schema_name})
            else:
                raw_sql = dict(zip(item["content"]["headers"], sql))
                query = raw_sql.pop("query")
                raw_sql.pop("usename")
                raw_sql.pop("application_name")
                raw_sql.pop("unique_sql_id")
                raw_sql.pop("duration")
                raw_sql.update({'debug_query_id': raw_sql.pop("query_id")})
                raw_sql.update({'db_name': raw_sql.pop("datname")})
            # deduplicate
            if query in unique_sqls:
                continue

            unique_sqls.append(query)
            result_rca = slow_sql_rca(query, **raw_sql)
            target.extend(result_rca)
    return index


@pipeline_tools(
    name="batch_slow_sql_rca",
    description="检查是否存在耗时较高的慢SQL，并对存在的慢SQL进行根因分析",
    params=[
        Param(name="start_time", description="开始时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="end_time", description="结束时间，格式为%Y-%m-%d %H:%M:%S", param_type="str")
    ]
)
@validate_return_format2
def batch_slow_sql_rca(start_time, end_time):
    index = 97
    target = [formatter_str({
        "zh": f"{chr(index)}. 获取当前存在的慢SQL:",
        "en": f"Collect the currently existing slow sql:"
    })]
    index += 1
    # 获取给定期间内存在的慢sql
    from_timestamp, to_timestamp = transfer_date_2_timestamp(start_time, end_time)
    params = {
        "data_source": "dbe_perf.statement_history",
        "schemas": None,
        "databases": None,
        "start_time": from_timestamp,
        "end_time": to_timestamp,
        # DBMind 侧单位为毫秒且默认 60ms, 显式传 0 表示不做时长过滤,
        # 由 statement_history 覆盖时间窗内的全部 SQL
        "duration": 0
    }
    slow_sql_list = workload_collection_call(params, limit=5)
    if not slow_sql_list:
        target.append(formatter_str({"zh": f"无慢sql产生. ", "en": f"No slow sql is produced."}))
    target.extend(slow_sql_list)
    index = rca_sql(slow_sql_list, index, target, True)
    tz = adjust_timezone(global_vars.configs.get('TIMEZONE', 'tz'))
    if abs(datetime.now(tz) - datetime.fromtimestamp(int(to_timestamp/1000), tz)) < timedelta(minutes=10):
        # Diagnose the SQL being executed
        target.append(formatter_str({
            "zh": f"{chr(index)}. 获取正在执行的sql",
            "en": f"Collect the currently existing sql:"
        }))
        params = {
            "data_source": "pg_stat_activity",
            "databases": None,
            "schemas": None,
            "duration": 0
        }
        slow_sql_list = workload_collection_call(params, limit=5)
        if not slow_sql_list:
            target.append(formatter_str({
                "zh": f"无正在执行的SQL. ",
                "en": f"No SQL being executed."
            }))
        target.extend(slow_sql_list)
        rca_sql(slow_sql_list, index, target, False)

    return True, target


@pipeline_tools(name="check_db_settings", description="检查数据库配置是否不优")
@validate_return_format2
def check_db_settings():
    # 检查数据库配置是否不优
    target = [formatter_str({
        "zh": f"检查当前数据库配置告警项：",
        "en": f"Check the current database configuration alert entry:"
    })]
    warnings = get_knob_warning()
    target.extend(warnings)
    for item in warnings:
        if item.get("type") == "table":
            target.append(formatter_str({
                "zh": f"针对每个告警项推荐建议值：",
                "en": f"Recommend values for each alarm item:"
            }))
            result_detail = knob_recommendation_details()
            target.extend(result_detail)
            break

    return True, target


@pipeline_tools(
    name="get_business_reasons",
    description="检查业务应用侧是否异常",
    params=[
        Param(name="start_time", description="开始时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="end_time", description="结束时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="instance", description="上报告警的数据库实例地址", param_type="str")
    ]
)
@validate_return_format2
def get_business_reasons(start_time, end_time, instance):
    """
    Determine the database running status
    alarm content: response_time_fluctuation_detector: The response time is abnormal.
    metric_filter: from_instance={ip}:{port},instance={deploy_ip}:{deploy_port},job=opengauss_exporter
    """
    flag = False
    index = 97
    # CPU不足10%、活跃会话数量个位数时非数据库内核问题
    target = [formatter_str({
        "zh": f"{chr(index)}. 获取当前cpu使用率：",
        "en": f"{chr(index)}. Check current cpu usage:"
    })]
    index += 1

    start_time_date = datetime.strptime(start_time, '%Y-%m-%d %H:%M:%S')
    time_10_minutes_ago_date = datetime.strptime(end_time, '%Y-%m-%d %H:%M:%S') - timedelta(minutes=10)
    start_time = min(time_10_minutes_ago_date, start_time_date).strftime('%Y-%m-%d %H:%M:%S')

    cpu_list = get_metric_by_instance_or_labels("os_cpu_user_usage", start_time, end_time, instance)
    target.extend(cpu_list)

    target.append(formatter_str({
        "zh": f"{chr(index)}. 获取当前活跃连接数：",
        "en": f"{chr(index)}. Check the current number of active connections:"
    }))
    conn_list = get_metric_by_instance_or_labels("opengauss_active_connection",
                                                 start_time, end_time, instance)
    target.extend(conn_list)

    # 计算均值
    cpu_content = [d["content"] for d in cpu_list if d["type"] == "graph"]
    conn_content = [d["content"] for d in conn_list if d["type"] == "graph"]
    if conn_content and cpu_content:
        cpu_usage = mean(cpu_content[0]["values"])
        conn_usage = mean(conn_content[0]["values"])
        if cpu_usage < 0.1 and conn_usage < 20:
            target.append(formatter_str({
                "zh": f"经分析数据库节点{instance}的CPU平均使用率不足10%且平均活跃会话数量小于20，因此内核侧运行状态健康.",
                "en": f"The cpu average usage of {instance} is less than 10% and "
                      f"the average number of active sessions is less than 20, running healthy. "
            }))
            target.append(formatter_str({
                "zh": "建议业务侧进行相关排查，比较常见的情况可能有如下原因：\n"
                      "应用服务器资源耗尽，CPU/IO/内存不足;\n"
                      "应用服务器和内核网络时延过高;\n"
                      "应用服务器处理查询结果慢，导致事务内SQL语句下发至内核慢等. ",
                "en": "It is recommended that the business side carry out relevant "
                      "investigations. The most common cases may have the following reasons: \n "
                      "application server resources are exhausted, "
                      "CPU/IO/ memory is insufficient;\n "
                      "Application server and kernel network latency is too high.\n"
                      "The application server is slow to process the query results, "
                      "resulting in a slow delivery of intra-transaction "
                      "SQL statements to the kernel, etc. "
            }))
        else:
            flag = True
            if cpu_usage >= 0.1 and conn_usage >= 20:
                p_str = "CPU平均使用率超10%,且平均活跃会话数量大于20"
            elif cpu_usage >= 0.1:
                p_str = "CPU平均使用率超10%"
            else:
                p_str = "平均活跃会话数量大于20"
            target.append(formatter_str({
                "zh": f"经分析{p_str}，需继续诊断数据库内核侧异常原因. ",
                "en": f"If the average CPU usage is more than 10% or the average number "
                      f"of active sessions is more than 20, it is necessary to continue "
                      f"to diagnose the cause of the anomaly inside the database. "
            }, color='red'))
    else:
        target.append(formatter_str({
            "zh": "工具执行异常. ",
            "en": "The tool executes an exception. "
        }))

    return flag, target


@pipeline_tools(
    name="get_database_size_status",
    description="检查数据库中占用空间最大的表",
    params=[
        Param(name="start_time", description="开始时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="end_time", description="结束时间，格式为%Y-%m-%d %H:%M:%S", param_type="str")
    ]
)
@validate_return_format2
def get_database_size_status(start_time, end_time):
    from_timestamp, to_timestamp = transfer_date_2_timestamp(start_time, end_time)
    instance = current_instance.get()
    target = []
    # check the status of all database
    response_result = get_sequence(
        metric_name="pg_database_size_bytes",
        instance=instance,
        from_timestamp=from_timestamp,
        to_timestamp=to_timestamp,
        fetch_all=True
    )
    if not response_result or not response_result[0]:
        target.append(formatter_str({
            "zh": "不能获取到数据库空间相关信息. ",
            "en": "Failed to obtain database space information. "
        }))
        return False, target

    database_info = []
    for item in response_result:
        database_info.append({"name": item.get("labels").get("datname"),
                              "value": round(item.get("values")[0], 2)})

    database_info = sorted(database_info, key=lambda x: x["value"], reverse=True)
    database_info = database_info[:5]
    target.append(formatter_str({
        "zh": "查看pg_database_size_bytes指标，结果显示前5个占用空间最大的数据库如下: ",
        "en": "The pg_database_size_bytes metric shows that "
              "top 5 databases with the largest space usage are as follows: "
    }))
    rows = [list(item.values()) for item in database_info]
    target.append(formatter_table(headers=["db", "size/MB"], rows=rows))
    target.append(formatter_str("\n"))
    return True, target


@pipeline_tools(
    name="rca_user_high_risk_operation",
    description="对用户高危操作进行根因分析",
    params=[
        Param(name="instance", description="发生告警的实例地址", param_type="str"),
        Param(name="metric_name",
              description="指标名称, 可选范围=[scanning_attack, brute_force_login_attack, "
                          "user_violation_attack]",
              param_type="str"),
        Param(name="start_time", description="开始时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="end_time", description="结束时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="alarm_content", description="告警内容，未指定则默认None", param_type="str")
    ]
)
@validate_return_format2
def rca_user_high_risk_operation(instance, metric_name, start_time, end_time, alarm_content=None):
    target = []
    scenario_name_list = metric_name.split(",")
    alarm_content_list = alarm_content.split("|")
    scenario_2_alarm_map = dict(zip(scenario_name_list, alarm_content_list))

    from_timestamp, to_timestamp = transfer_date_2_timestamp(start_time, end_time)

    for index, scenario in enumerate(SCENARIO_MAP):
        metric_list = SCENARIO_MAP[scenario]
        target.append(formatter_title({
            "zh": f"{chr(index + 97)}. 检查{REASON_TRANSLATION.get(scenario)}. ",
            "en": f"{chr(index + 97)}. check {scenario}. "
        }, level=3))

        if scenario not in scenario_name_list:
            for metric_name in metric_list:
                response_result = get_sequence(
                    metric_name=metric_name,
                    instance=instance,
                    from_timestamp=from_timestamp,
                    to_timestamp=to_timestamp,
                    fetch_all=False
                )
                if not response_result or not response_result[0]:
                    raise CustomToolException({
                        "zh": f"获取指标{METRIC_TRANSLATION.get(metric_name, metric_name)}数据失败. ",
                        "en": f"Failed to get sequences: {metric_name}. "
                    })

                values = response_result[0].get("values")
                timestamps = response_result[0].get("timestamps")
                target.append(formatter_str({
                    "zh": f"{METRIC_TRANSLATION.get(metric_name, metric_name)}正常. ",
                    "en": f"{metric_name} is normal. "
                }))
                target.append(formatter_graph(
                    timestamps,
                    values,
                    title="-".join([metric_name, response_result[0].get("labels", {}).get("from_instance", "")])
                ))

        else:
            alarm_content = scenario_2_alarm_map.get(scenario)
            regex_pattern = re.compile(r"had ([0-9]+) anomalies in metric:([a-z_]+)")
            match_result = regex_pattern.findall(alarm_content)
            metric_2_anomaly_num_map = {item[1]: int(item[0]) for item in match_result}
            for metric_name in metric_list:
                anomaly_nums = metric_2_anomaly_num_map.get(metric_name, 0)
                if anomaly_nums == 0:
                    target.append(formatter_str({
                        "zh": f"{METRIC_TRANSLATION.get(metric_name, metric_name)}正常. ",
                        "en": f"{metric_name} is normal. "
                    }))
                else:
                    target.append(formatter_str({
                        "zh": f"{METRIC_TRANSLATION.get(metric_name, metric_name)}出现异常. ",
                        "en": f"{metric_name} is abnormal. "
                    }, color='red'))

                response_result = get_sequence(
                    metric_name=metric_name,
                    instance=instance,
                    from_timestamp=from_timestamp,
                    to_timestamp=to_timestamp,
                    fetch_all=False
                )
                if not response_result or not response_result[0]:
                    raise CustomToolException({
                        "zh": f"获取指标{METRIC_TRANSLATION.get(metric_name, metric_name)}数据失败. ",
                        "en": f"Failed to get sequences: {metric_name}. "
                    })

                values = response_result[0].get("values")
                timestamps = response_result[0].get("timestamps")
                target.append(formatter_graph(
                    timestamps,
                    values,
                    title="-".join([metric_name, response_result[0].get("labels", {}).get("from_instance", "")])
                ))
    return True, target


@pipeline_tools(
    name="rca_high_cpu_usage",
    description="诊断cpu使用率高的原因是否与业务压力增大以及磁盘IO时延相关",
    params=[
        Param(name="start_time", description="开始时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="end_time", description="结束时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="metric_filter", description="指标过滤条件，要求格式为：from_instance=*.*.*.*",
              param_type="str", required=False)
    ]
)
@validate_return_format2
def rca_high_cpu_usage(start_time: str, end_time: str, metric_filter: str):
    target = [formatter_str({
        "zh": "检查当前业务负载是否增加以及磁盘的IO时延情况：\n",
        "en": f"Check the current number of active connections:\n"
    })]

    start_timestamp, end_timestamp = transfer_date_2_timestamp(start_time, end_time)
    flag, raw_result = metric_diagnosis_raw(
        metric_name="os_cpu_user_usage",
        start_time=start_timestamp,
        end_time=end_timestamp,
        alarm_cause=["high_cpu_usage"],
        metric_filter=metric_filter
    )

    if raw_result:
        result = generate_metric_diagnosis_output(raw_result, ["high_cpu_usage"])
    else:
        result = [
            formatter_str({
                "zh": f"在{start_time}到{end_time}期间未诊断出任何异常. ",
                "en": f"Nothing unusual was found between {start_time} and {end_time}. "
            })
        ]

    target.extend(result)
    return flag, target


@pipeline_tools(
    name="rca_long_transaction",
    description="查询当前存在的长事务, 并进行根因分析",
    params=[
        Param(name="metric_name", description="指标名称", param_type="str"),
        Param(name="start_time", description="开始时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="end_time", description="结束时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="metric_filter", description="指标过滤条件，要求格式为：from_instance=*.*.*.*,unique_sql_id=*",
              param_type="str", required=False)
    ]
)
@validate_return_format2
def rca_long_transaction(metric_name: str, start_time: str, end_time: str, metric_filter):
    """ Obtain the existing long transactions and perform root cause analysis """
    to_timestamp = int(datetime.strptime(end_time, "%Y-%m-%d %H:%M:%S").timestamp()) * 1000
    if start_time:
        from_timestamp = int(datetime.strptime(start_time, "%Y-%m-%d %H:%M:%S").timestamp()) * 1000
        to_timestamp = min(to_timestamp, from_timestamp + 30 * 60 * 1000)
    else:
        from_timestamp = to_timestamp - 10 * 60 * 1000

    if isinstance(metric_filter, str):
        metric_filter = string_to_dict(metric_filter)

    if metric_name in ['opengauss_cpu_usage', 'opengauss_mount_usage']:
        metric_filter = {'from_instance': f'{metric_filter.get("ip")}:{metric_filter.get("port")}'}
    elif metric_name in ['os_cpu_user_usage', 'os_disk_usage']:
        metric_filter = {'from_instance': current_instance.get()}

    instance = metric_filter.get('from_instance')
    metric_filter = json.dumps(metric_filter)

    target = list()
    related_seqs = get_sequence(
        metric_name="pg_long_transaction_count",
        instance=instance,
        from_timestamp=from_timestamp,
        to_timestamp=to_timestamp,
        fetch_all=True
    )
    if not related_seqs:
        return False, [formatter_str({
            "zh": "无长事务. ",
            "en": "There is no long transaction. "
        })]

    kwargs = {
        "metric_name": "pg_long_transaction_count",
        "start_time": from_timestamp,
        "end_time": to_timestamp,
        "alarm_cause": ["long_transaction"],
        "metric_filter": metric_filter
    }
    insight = metric_diagnosis_insight(**kwargs)
    long_xact_mem_ctx = insight.get("check_long_transaction_memory_context_snapshot", [])
    long_xact_mem_ctx = sorted(long_xact_mem_ctx, key=lambda x: -x["size_in_mb"])[:5]
    wait_status = insight.get("check_wait_status", [])

    mem_ctx_headers = list(long_xact_mem_ctx[0].keys()) if long_xact_mem_ctx else []
    mem_ctx_rows = [list(item.values()) for item in long_xact_mem_ctx]

    insight_headers = ["db_name", "instance", "pid", "sessionid", "query_id", "unique_sql_id", "query",
                       "wait_status", "wait_event", "lockmode", "block_sessionid"]

    idle_in_transaction_rows = list()
    active_rows = list()
    idle_target = list()
    for line in wait_status:
        if line.get("state") == "idle in transaction":
            idle_in_transaction_rows.append([
                line.get("datname"),  # db_name
                line.get("from_instance"),  # instance
                line.get("pid"),
                line.get("sessionid"),
                line.get("query_id"),
                line.get("unique_sql_id"),
                line.get("query"),
                line.get("wait_status"),
                line.get("wait_event"),
                line.get("lockmode"),
                line.get("block_sessionid")
            ])
            idle_target.append(formatter_str(
                f'SELECT pg_catalog.pg_terminate_session({line.get("pid")},{line.get("sessionid")});\n'
            ))
        else:
            active_rows.append([
                line.get("datname"),  # db_name
                line.get("from_instance"),  # instance
                line.get("pid"),
                line.get("sessionid"),
                line.get("query_id"),
                line.get("unique_sql_id"),
                line.get("query"),
                line.get("wait_status"),
                line.get("wait_event"),
                line.get("lockmode"),
                line.get("block_sessionid")
            ])

    target.append(formatter_title({
        "zh": "a. 检查是否存在状态为idle in transaction的长事务",
        "en": "a. Check if there is a long transaction with the status idle in transaction"
    }, 3))
    if idle_in_transaction_rows:
        target.append(formatter_str({
            "zh": "存在状态为idle in transaction的长事务，表明事务未提交. 具体信息如下：",
            "en": "There are long transactions whose status are idle in transaction, "
                  "indicating that they are not committed. The details are as follows: "
        }, color='red'))
        target.append(formatter_table(headers=insight_headers, rows=idle_in_transaction_rows))
        target.append(formatter_str("\n"))
        target.append(formatter_str({
            "zh": f"建议排查该事务未提交原因，或通过会话查杀终止该事务，查杀命令如下：\n",
            "en": "It is recommended to investigate the reason for the uncommitted transaction, "
                  "or to terminate the transaction by session killing, as follows:"
        }))
        target.extend(idle_target)
    else:
        target.append(formatter_str({
            "zh": "无状态为idle in transaction的长事务产生",
            "en": "No long transaction with state idle in transaction is generated"
        }))
    target.append(formatter_title({
        'zh': "b. 检查是否存在状态为active的长事务",
        'en': "b. Check if there is a long transaction which is active."
    }, level=3))
    if active_rows:
        target.append(formatter_str({
            "zh": "存在当前状态为active的长事务，具体如下：",
            "en": "There are long transactions whose status are active now, details are as follows:"
        }, color='red'))
        target.append(formatter_table(headers=insight_headers, rows=active_rows))
        target.append(formatter_str("\n"))
    else:
        target.append(formatter_str({
            "zh": "无状态为active的长事务产生",
            "en": "No long transaction with state active is generated"
        }))

    if (idle_in_transaction_rows or active_rows) and long_xact_mem_ctx:
        target.append(formatter_title({
            "zh": "获取当前TOP内存上下文的占用空间，具体如下：",
            "en": "Get the occupied space of current TOP memory context, details are as follows:"
        }, 3))
        target.append(formatter_table(mem_ctx_headers, mem_ctx_rows))

    target.append(formatter_title({
        'zh': 'c. 检查oldestxmin推进状态',
        'en': 'c. check oldestxmin status'
    }, 3))
    if isinstance(instance, str) and INSTANCE_PATTERN.match(instance):
        oldestxmin_result = examine_oldestxmin(from_timestamp, to_timestamp, instance)
        target.extend(oldestxmin_result)
    else:
        target.append(formatter_str({
            'zh': '告警详情中缺少instance信息，无法检查oldestxmin，请从其他方面诊断根因。',
            'en': 'The instance information is missing in the alarm details and the oldestxmin cannot be checked. '
                  'Please investigate the root cause from other aspects.'
        }))

    return True, target


def examine_oldestxmin(from_timestamp, to_timestamp, instance):
    target = []
    one_hour_later = from_timestamp + 60 * 60 * 1000
    to_timestamp = max(to_timestamp, one_hour_later)
    metric_name = "pg_txid_oldestxmin"
    sequences = get_sequence(
        metric_name=metric_name,
        instance=instance,
        from_timestamp=from_timestamp,
        to_timestamp=to_timestamp,
        fetch_all=True
    )
    if not sequences:
        return [formatter_str({
            "zh": "获取oldextxmin数据失败. ",
            "en": "Failed to obtain oldextxmin data. "
        })]

    is_abnormal = False
    for sequence in sequences:
        timestamps, values = down_sampling(sequence.get('timestamps', []), sequence.get('values', []))
        status = (values[-1] - values[0]) > 0
        graph_title = metric_name + ' ' + sequence.get('labels').get('from_instance')
        if status:
            target.append(formatter_str({
                'zh': f'{instance}节点的oldestxmin正常推进，未发现异常， 如下图所示',
                'en': f'The oldestxmin of the node {instance} is advanced normally and no exception is found,'
                      f' as shown in the figure below'
            }))
        else:
            target.append(formatter_str({
                'zh': f'{instance}节点的oldestxmin状态异常，未正常推进， 如下图所示',
                'en': f'The oldestxmin status of the node {instance} is abnormal and is not advancing normally, '
                      f'as shown in the figure below'
            }, color='red'))
            is_abnormal = True

        target.append(formatter_graph(timestamps, values, title=graph_title))

    if not is_abnormal:
        target.append(formatter_str({
            'zh': '经检查，oldestxmin状态正常，请从其他方面查找长事务的原因',
            'en': 'After checking, the status of oldestxmin is normal. Please find the reason for '
                  'the long transaction from other aspects.'
        }))
    else:
        target.append(formatter_str({
            'zh': '经检查，oldestxmin状态异常，请及时排查原因',
            'en': 'After checking, the status of oldestxmin is abnormal. Please investigate the cause in time.'
        }))

    return target


@pipeline_tools(
    name="rca_high_mem_usage",
    description="从动态内存、共享内存、非数据库内存、其他内存等方面诊断内存飙高或内存泄漏的原因",
    params=[
        Param(name="start_time", description="开始时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="end_time", description="结束时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="metric_filter", description="指标过滤条件，要求格式为：instance=*.*.*.*",
              param_type="str", required=False)
    ]
)
@validate_return_format2
def rca_high_mem_usage(start_time: str, end_time: str, metric_filter: str):
    tz = adjust_timezone(global_vars.configs.get('TIMEZONE', 'tz'))
    from_timestamp, to_timestamp = transfer_date_2_timestamp(start_time, end_time)

    # 内存检查
    current_timestamp = int(datetime.now(tz).timestamp() * 1000)
    hour_timedelta = math.ceil((current_timestamp - from_timestamp) / (60 * 60 * 1000))
    memory_check_url = urljoin(get_dbmind_from_context(), "app/memory-check")
    response = dbmind_request("get", memory_check_url, params={"latest_hours": hour_timedelta})
    if response.status_code != 200 or "data" not in response.json():
        logging.warning(f"dbmind api app/memory-check调用失败：{response.json()}")
        raise CustomToolException({
                        "zh": f"rca_high_mem_usage工具调用失败.请检查工具api接口是否连通",
                        "en": f"rca_high_mem_usage tool call failed. "
                              f"Please check whether the tool API interface is connected. "
                    })

    memory_check_result = response.json().get("data")

    large_dynamic_used_shrctx_headers, large_dynamic_used_shrctx_rows = get_large_dynamic_used_shrctx_detail(
        memory_check_result)

    large_dynamic_used_memory_headers, large_dynamic_used_memory_rows = get_large_dynamic_used_memory_detail(
        memory_check_result)

    topk_session_memory_sql_all_rows, topk_session_memory_sql_headers, topk_session_memory_sql_valid_rows = (
        get_topk_session_memory_sql(memory_check_result))

    _, result = metric_diagnosis_raw(
        metric_name="os_mem_usage",
        start_time=from_timestamp,
        end_time=to_timestamp,
        reason_name=['dynamic_memory_rise', 'shared_memory_rise', 'non_db_memory_rise', 'other_memory_rise',
                     'massive_login_denies', 'heavy_sessions'],
        metric_filter=metric_filter
    )

    index = 97
    target = [
        formatter_title({
            "zh": f"{chr(index)}. 检查动态内存的使用情况. ",
            "en": f"{chr(index)}. Check the dynamic memory usage. "
        }, level=3)
    ]
    index += 1
    if "dynamic_memory_rise" in result[1].split(","):
        target.append(formatter_str({
            'zh': '经检查，动态内存异常，状态如下图所示',
            'en': 'After inspection, the status of dynamic memory is abnormal, '
                  'and the status is as shown in the figure below'
        }, color='red'))
        related_sequences = result[4].get('dynamic_memory_rise')
    else:
        target.append(formatter_str({
            'zh': '经检查，动态内存状态正常，如下图所示',
            'en': 'After inspection, the status of dynamic memory is normal, '
                  'and the status is as shown in the figure below'
        }))
        related_sequences = result[3].get('dynamic_memory_rise')
    for sequence in related_sequences:
        title = sequence.get('labels').get('type') + ' ' + sequence.get('labels').get('from_instance')
        target.append(formatter_graph(sequence.get('timestamps'), sequence.get('values'), title=title))
    if "dynamic_memory_rise" in result[1].split(",") and large_dynamic_used_memory_rows:
        target.append(formatter_str({
            "zh": "\n动态内存占用率高的上下文如下表所示: ",
            "en": "Context with high dynamic memory usage is shown in the following table: "
        }))
        target.append(
            formatter_table(
                large_dynamic_used_memory_headers,
                [[item[0], item[1]] for item in large_dynamic_used_memory_rows]
            )
        )

        large_dynamic_used_memory_context_rows = [
                                                     item for item in large_dynamic_used_memory_rows if item[2]
                                                 ][:3]
        target.append(formatter_str("\n"))
        if large_dynamic_used_memory_context_rows:
            target.append(formatter_str({
                "zh": f"内存占用最高的前3个context的详细信息如下: ",
                "en": "The details of the top three contexts with "
                      "the highest memory usage are as follows: "
            }))

        for content in large_dynamic_used_memory_context_rows:
            target.append(formatter_str(f"{content[0]} size: {content[1]}MB"))
            target.append(formatter_table(["file", "line", "size"], content[2]))
            target.append(formatter_str("\n"))

    target.append(formatter_title({
        "zh": f"{chr(index)}.检查共享内存的使用情况. ",
        "en": f"{chr(index)}. Check the shared memory usage. "
    }, level=3))
    index += 1
    if "shared_memory_rise" in result[1].split(","):
        target.append(formatter_str({
            'zh': '经检查，共享内存状态异常，如下图所示',
            'en': 'After inspection, the status of shared memory is abnormal, '
                  'and the status is as shown in the figure below'
        }, color='red'))
        related_sequences = result[4].get('shared_memory_rise')
    else:
        target.append(formatter_str({
            'zh': '经检查，共享内存状态正常，如下图所示',
            'en': 'After inspection, the status of shared memory is normal, '
                  'and the status is as shown in the figure below'
        }))
        related_sequences = result[3].get('shared_memory_rise')
    for sequence in related_sequences:
        title = sequence.get('labels').get('type') + ' ' + sequence.get('labels').get('from_instance')
        target.append(formatter_graph(sequence.get('timestamps'), sequence.get('values'), title=title))
    if "shared_memory_rise" in result[1].split(",") and large_dynamic_used_shrctx_rows:
        target.append(formatter_str({
            "zh": "\n共享内存占用率高的上下文如下表所示: ",
            "en": "Context with high shared memory usage is shown in the following table: "
        }))
        target.append(
            formatter_table(
                large_dynamic_used_shrctx_headers,
                [[item[0], item[1]] for item in large_dynamic_used_shrctx_rows]
            )
        )

        target.append(formatter_str("\n"))
        large_dynamic_used_shrctx_context_rows = [
                                                     item for item in large_dynamic_used_shrctx_rows if item[2]
                                                 ][:3]

        if large_dynamic_used_shrctx_context_rows:
            target.append(formatter_str({
                "zh": f"内存占用最高的前3个context的详细信息如下: ",
                "en": "The details of the top three contexts with "
                      "the highest memory usage are as follows: "
            }))

        for content in large_dynamic_used_shrctx_context_rows:
            target.append(formatter_str(f"{content[0]} size: {content[0]}MB"))
            target.append(formatter_table(["file", "line", "size"], content[2]))
            target.append(formatter_str("\n"))

    if (("shared_memory_rise" in result[1].split(",")) or ('dynamic_memory_rise' in result[1].split(","))
            and topk_session_memory_sql_all_rows):
        target.append(formatter_title({
            "zh": f"{chr(index)}. 查看内存上下文占用率高的TOP SQL",
            "en": f"{chr(index)}. Check the top sql with high memory context usage."
        }, level=3))
        index += 1
        target.append(formatter_table(headers=topk_session_memory_sql_headers, rows=topk_session_memory_sql_all_rows))
        if topk_session_memory_sql_valid_rows:
            top1_sql_detail = dict(zip(topk_session_memory_sql_headers, topk_session_memory_sql_all_rows[0]))
            context_name = top1_sql_detail.get('contextname')
            sql_statement = top1_sql_detail.get('query')
            target.append(formatter_str({
                "zh": f"\n检测到可能导致内存使用率升高的SQL语句: 上下文为：{context_name}， top 1 sql为：{sql_statement}",
                "en": f"\nSQL statements that may cause an increase in memory usage have been detected. "
                      f"context name is {context_name}, the top 1 sql is {sql_statement}"
            }))
        else:
            target.append(formatter_str({
                "zh": "\n未检测到可能导致内存使用率升高的SQL语句",
                "en": "\nNo SQL statements that may cause an increase in memory usage have been detected"
            }))

    target.append(formatter_title({
        "zh": f"{chr(index)}. 检查非数据库内存的使用情况. ",
        "en": f"{chr(index)}. Check the non_db memory usage. "
    }, level=3))
    index += 1
    if "non_db_memory_rise" in result[1].split(","):
        target.append(formatter_str({
            'zh': '经检查，非数据库内存状态异常，如下图所示',
            'en': 'After inspection, the status of non_db memory is abnormal, '
                  'and the status is as shown in the figure below'
        }, color='red'))
        related_sequences = result[4].get('non_db_memory_rise')
    else:
        target.append(formatter_str({
            'zh': '经检查，非数据库内存状态正常，如下图所示',
            'en': 'After inspection, the status of non_db memory is normal, '
                  'and the status is as shown in the figure below'
        }))
        related_sequences = result[3].get('non_db_memory_rise')
    for sequence in related_sequences:
        title = sequence.get('name') + ' ' + sequence.get('labels').get('from_instance')
        target.append(formatter_graph(sequence.get('timestamps'), sequence.get('values'), title=title))

    target.append(formatter_title({
        "zh": f"{chr(index)}. 检查其他内存的使用情况. ",
        "en": f"{chr(index)}. Check other memory usage. "
    }, level=3))
    index += 1
    if "other_memory_rise" in result[1].split(","):
        target.append(formatter_str({
            'zh': '经检查，其他内存状态异常，如下图所示',
            'en': 'After inspection, the status of other memory is abnormal, '
                  'and the status is as shown in the figure below'
        }, color='red'))
        related_sequences = result[4].get('other_memory_rise')
    else:
        target.append(formatter_str({
            'zh': '经检查，其他内存状态正常，如下图所示',
            'en': 'After inspection, the status of other memory is normal, '
                  'and the status is as shown in the figure below'
        }))
        related_sequences = result[3].get('other_memory_rise')
    for sequence in related_sequences:
        title = sequence.get('labels').get('type') + ' ' + sequence.get('labels').get('from_instance')
        target.append(formatter_graph(sequence.get('timestamps'), sequence.get('values'), title=title))

    target.append(formatter_title({
        "zh": f"{chr(index)}. 检查用户大量登录失败场景. ",
        "en": f"{chr(index)}. Check user login failure scenarios"
    }, level=3))
    index += 1
    if "massive_login_denies" in result[1].split(","):
        target.append(formatter_str({
            'zh': '经检查，存在大量用户登录失败，如下图所示',
            'en': 'After inspection, user failed to log in too many times, '
                  'and the metric status is as shown in the figure below'
        }, color='red'))
        related_sequences = result[4].get('massive_login_denies')
    else:
        target.append(formatter_str({
            'zh': '经检查，用户登录状态正常，如下图所示',
            'en': 'After inspection, user login status is normal, '
                  'and the status is as shown in the figure below'
        }))
        related_sequences = result[3].get('massive_login_denies')
    for sequence in related_sequences:
        title = sequence.get('name') + ' ' + sequence.get('labels').get('from_instance')
        target.append(formatter_graph(sequence.get('timestamps'), sequence.get('values'), title=title))

    target.append(formatter_title({
        "zh": f"{chr(index)}. 检查连接数情况. ",
        "en": f"{chr(index)}. Check the status of active connection"
    }, level=3))
    index += 1
    if "heavy_sessions" in result[1].split(","):
        target.append(formatter_str({
            'zh': '经检查，连接数异常上涨，如下图所示',
            'en': 'After inspection, the number of connections increases abnormally, '
                  'and the metric status is as shown in the figure below'
        }, color='red'))
        related_sequences = result[4].get('heavy_sessions')
    else:
        target.append(formatter_str({
            'zh': '经检查，连接数正常，如下图所示',
            'en': 'After inspection, the status of active connection is normal, '
                  'and the status is as shown in the figure below'
        }))
        related_sequences = result[3].get('heavy_sessions')
    for sequence in related_sequences:
        title = sequence.get('name') + ' ' + sequence.get('labels').get('from_instance')
        target.append(formatter_graph(sequence.get('timestamps'), sequence.get('values'), title=title))

    return result[1] != 'Unknown', target


def get_topk_session_memory_sql(memory_check_result):
    """get_topk_session_memory_sql from memory_check result"""
    topk_session_memory_sql_headers = ['application_name', 'contextname', 'pid', 'sessionid', 'query', 'query_start',
                                       'running_time', 'freesize/MB', 'totalsize/MB', 'usedsize/MB']
    topk_session_memory_sql_all_rows = []
    topk_session_memory_sql_valid_rows = []
    top_sql_count = 0
    for sql_detail in memory_check_result.get('topk_session_memory_sql', []):
        if sql_detail.get('query') is None or sql_detail.get('query').strip() == '' or sql_detail.get(
                'application_name') == 'DBMind-openGauss-exporter':
            continue
        top_sql_count += 1
        if top_sql_count == 11:
            break
        topk_session_memory_sql_all_rows.append([sql_detail.get(key, None) for key in topk_session_memory_sql_headers])
        if sql_detail.get('application_name').upper() not in ['COMMSTATUSCHECK', 'WORKLOAD']:
            topk_session_memory_sql_valid_rows.append(
                [sql_detail.get(key, None) for key in topk_session_memory_sql_headers])
    return topk_session_memory_sql_all_rows, topk_session_memory_sql_headers, topk_session_memory_sql_valid_rows


def get_large_dynamic_used_memory_detail(memory_check_result):
    """get large_dynamic_used_memory_detail from memory_check result"""
    large_dynamic_used_memory_headers = ["context_name", "size/MB", 'files_detail']
    large_dynamic_used_memory_rows = []
    for index, (context_name, detail) in enumerate(memory_check_result["large_dynamic_used_memory"]["data"].items()):
        if index == 3:
            break
        related_files = detail.get("detail", [])
        files_detail = []
        for idx, item in enumerate(related_files):
            if idx == 5:
                break
            files_detail.append([item.get("file"), item.get("line"), item.get("size")])

        large_dynamic_used_memory_rows.append(
            [context_name, round(float(detail.get("totalsize")), 2), files_detail]
        )
    large_dynamic_used_memory_rows = sorted(
        large_dynamic_used_memory_rows, key=lambda x: x[1], reverse=True
    )
    return large_dynamic_used_memory_headers, large_dynamic_used_memory_rows


def get_large_dynamic_used_shrctx_detail(memory_check_result):
    """get large_dynamic_used_shrctx_detail from memory_check result"""
    large_dynamic_used_shrctx_headers = ["context_name", "size/MB", "files_detail"]
    large_dynamic_used_shrctx_rows = []
    for index, (context_name, detail) in enumerate(memory_check_result["large_dynamic_used_shrctx"]["data"].items()):
        if index == 3:
            break
        related_files = detail.get("detail", [])
        files_detail = []
        for idx, item in enumerate(related_files):
            if idx == 5:
                break
            files_detail.append([item.get("file"), item.get("line"), item.get("size")])

        large_dynamic_used_shrctx_rows.append(
            [context_name, round(float(detail.get("totalsize")), 2), files_detail]
        )
    large_dynamic_used_shrctx_rows = sorted(
        large_dynamic_used_shrctx_rows, key=lambda x: x[1], reverse=True
    )
    return large_dynamic_used_shrctx_headers, large_dynamic_used_shrctx_rows


@pipeline_tools(
    name="rca_leaked_fds",
    description="检查数据库进程句柄占用情况",
    params=[
        Param(name="metric_name", description="指标名称,可选范围=[os_disk_usage, opengauss_mount_usage]",
              param_type="str"),
        Param(name="start_time", description="开始时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="end_time", description="结束时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="metric_filter",
              description="磁盘使用率高的告警的metric_filter，要求格式为：device=xx,from_instance=*.*.*.*",
              param_type="str", required=False)
    ]
)
@validate_return_format2
def rca_leaked_fds(metric_name, start_time, end_time, metric_filter):
    """Handle leak root cause diagnosis"""
    source_metric_filter = string_to_dict(metric_filter)
    metric_name = metric_name if metric_name in ['opengauss_mount_usage', 'os_disk_usage'] else "os_disk_usage"

    instance = source_metric_filter.get(get_data_source_flag(metric_name))

    target = []
    from_timestamp, to_timestamp = transfer_date_2_timestamp(start_time, end_time)
    response_result = get_sequence(
        metric_name="opengauss_process_leaked_fds",
        instance=instance,
        from_timestamp=from_timestamp,
        to_timestamp=to_timestamp,
        fetch_all=True
    )
    if not response_result:
        target.append(formatter_str({
            "zh": "不能获取到当前数据库进程句柄泄漏相关信息，请从其他方面诊断磁盘使用率高的根因",
            "en": "Failed to get the status of process handle leakage. "
                  "Please investigate the root cause from other aspects."
        }))
        return False, target
    exist_abnormal = False
    leaked_fds_detail = []
    for sequence in response_result:
        is_abnormal = False
        if not sequence.get('values'):
            continue
        if sequence.get('values')[-1] > 0:
            is_abnormal = True
            exist_abnormal = True
        leaked_fds_detail.append(formatter_graph(
            sequence.get("timestamps"),
            sequence.get("values"),
            title=f"opengauss_process_leaked_fds"
                  f"{'-instance:' + sequence.get('labels', {}).get('from_instance', '')}"
                  f"{'-pid:' + sequence.get('labels', {}).get('pid', '')}",
            color='red' if is_abnormal else 'black',
        ))
    status = {
        'zh': '异常',
        'en': 'abnormal'
    } if exist_abnormal else {
        'zh': '正常',
        'en': 'normal'
    }
    target.append(formatter_str({
        "zh": f"当前实例句柄占用{status.get('zh')}，具体变化趋势为: ",
        "en": f"The current process handle leakage is {status.get('en')}, as shown in the following figure: "
    }, color='red' if exist_abnormal else 'black'))
    if leaked_fds_detail:
        target.extend(leaked_fds_detail)
    return True, target


@pipeline_tools(
    name="rca_ping_lag",
    description="检查网络延迟情况",
    params=[
        Param(name="start_time", description="开始时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="end_time", description="结束时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="metric_filter", description="指标过滤条件，要求格式为：source=*.*.*.*,target=*", param_type="str")
    ]
)
@validate_return_format2
def rca_ping_lag(start_time, end_time, metric_filter):
    """Network latency diagnosis"""
    target = []
    metric_filter_dict = string_to_dict(metric_filter)
    target.append(formatter_str({
        "zh": f"从{metric_filter_dict.get('source')} "
              f"ping {metric_filter_dict.get('target')} 网络延迟检测情况: ",
        "en": f"The network latency from {metric_filter_dict.get('source')} to "
              f"{metric_filter_dict.get('target')} is checked as follows:"
    }))
    abnormal_res = get_metric_anomaly(
        "opengauss_ping_lag", start_time, end_time,
        category="threshold", labels=metric_filter)
    target.extend(abnormal_res)
    return True, target


@pipeline_tools(
    name="rca_ping_packet_rate",
    description="检查网络丢包率情况",
    params=[
        Param(name="start_time", description="开始时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="end_time", description="结束时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="metric_filter", description="指标过滤条件，要求格式为：source=*.*.*.*,target=*", param_type="str")
    ]
)
@validate_return_format2
def rca_ping_packet_rate(start_time, end_time, metric_filter):
    target = []
    metric_filter_dict = string_to_dict(metric_filter)
    target.append(formatter_str({
        "zh": f"从{metric_filter_dict.get('source')}到{metric_filter_dict.get('target')}网络丢包率检测情况: ",
        "en": f"The network packet loss rate between {metric_filter_dict.get('source')} to "
              f"{metric_filter_dict.get('target')} is checked as follows: "
    }))
    abnormal_res = get_metric_anomaly(
        "opengauss_ping_packet_rate", start_time, end_time,
        category="threshold", labels=metric_filter)
    target.extend(abnormal_res)
    return True, target


def metric_diagnosis_detail(start_time, end_time, metric_name, instance, metric_filter):
    """metric rca"""
    from_timestamp, to_timestamp = transfer_date_2_timestamp(start_time, end_time)
    target = []
    _, result = metric_diagnosis_raw(
        metric_name="os_disk_await",
        alarm_cause=["high_io_delay"],
        start_time=from_timestamp,
        end_time=to_timestamp,
        metric_filter=metric_filter
    )

    # show all item of anomaly data
    data_list = list(result[4].values()) if result else {}
    advice = result[2] if result else ""
    for item in data_list:
        if not item:
            continue
        seq = item[0]
        metric = seq.get("name")
        target.append(formatter_str({
            "zh": f"指标{metric}在{start_time}到{end_time}期间异常. ",
            "en": f"The metric {metric} abnormal. "
        }, color='red'))
        target.append(formatter_str({
            "zh": f"建议如下：{advice}",
            "en": f"{advice}"
        }, color='red'))
        title = (
            f"metric: {metric_name}, "
            f"device:{seq.get('labels').get('device')}, "
            f"instance:{instance}"
        )
        target.append(
            formatter_graph(
                timestamps=seq.get("timestamps"),
                values=seq.get("values"),
                title=title
            )
        )
    return target


def get_metric_sequence(metric_name, instance, from_timestamp, to_timestamp, metric_filter):
    """获取指标数据"""
    response_result = get_sequence(
        metric_name=metric_name,
        instance=instance,
        from_timestamp=from_timestamp,
        to_timestamp=to_timestamp,
        fetch_all=False,
        labels=metric_filter
    )
    if response_result and response_result[0]:
        sequence = response_result[0]
        if sequence:
            return [formatter_graph(
                    timestamps=sequence.get("timestamps"),
                    values=sequence.get("values"),
                    title=generate_title(metric_name, sequence.get('labels')))]
    return []


@pipeline_tools(
    name="rca_high_io",
    description="分析磁盘IO使用率、磁盘IO时延迟高原因",
    params=[
        Param(name="metric_name", description="指标名称,可选范围=[os_disk_await, os_disk_io_read_delay]",
              param_type="str"),
        Param(name="start_time", description="开始时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="end_time", description="结束时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="metric_filter", description="指标过滤条件，要求格式为：device=xx,from_instance=*.*.*.*,"
                                                " 等于号后为必填充项，如无法给定则删除该字段",
              param_type="str", required=False)
    ]
)
@validate_return_format2
def rca_high_io(metric_name, start_time, end_time, metric_filter):
    from_timestamp, to_timestamp = transfer_date_2_timestamp(start_time, end_time)
    instance = string_to_dict(metric_filter).get('from_instance')
    device = string_to_dict(metric_filter).get('device')
    metric_name = metric_name if metric_name in ["os_disk_await", "os_disk_io_read_delay"] else "os_disk_await"

    # step number
    index = 97
    target = [formatter_title({
        "zh": f"针对指标{metric_name}进行根因分析",
        "en": f"Perform root cause analysis on the {metric_name} metric"}, level=4, color='black')]
    if not instance:
        instance = current_instance.get()
    general_scene = False
    if not device or device == 'xx':
        general_scene = True
        # get device first
        device = get_db_device(instance, from_timestamp, to_timestamp)
        if device:
            # update metric_filter
            if metric_filter:
                metric_filter = metric_filter.replace("device=xx", f"device={device}")
                metric_filter += f",device={device}"
            else:
                metric_filter = f"device={device},from_instance={instance}"
        target.append(formatter_title({
            "zh": f"{chr(index)}. 获取实例{instance}所在磁盘",
            "en": f"{chr(index)}. Get the disk where the instance {instance} is located"}, level=4, color='black'))
        target.append(formatter_str({
            "zh": f"查询到实例{instance}所在磁盘为：{device if device else '未查询到所在磁盘'}",
            "en": f"The disk where the instance {instance} is located is"
                  f" {device if device else 'The disk was not found.'}"}))
        index += 1

    if metric_name == "os_disk_await":
        target.append(formatter_title({
            "zh": f"{chr(index)}. 检查io等待、io队列、io使用率指标是否异常",
            "en": f"{chr(index)}. Check whether io latency, usage, and io queue indicators are abnormal"
        }, level=4, color='black'))
        index += 1

        if general_scene:
            for item in ["os_disk_await", "os_disk_ioutils"]:
                abnormal_res = get_metric_anomaly(item, start_time, end_time, category="threshold")
                target.extend(abnormal_res)
            data_list = get_metric_sequence("os_disk_io_queue_length",
                                            instance,
                                            from_timestamp,
                                            to_timestamp,
                                            metric_filter)
            target.extend(data_list)
            target.append(formatter_str({
                "zh": f"经分析os_disk_io_queue_length指标超过阈值. ",
                "en": f"The metric os_disk_io_queue_length exceeds the threshold. "
            }, color='red'))
        else:
            for item in ["os_disk_await", "os_disk_ioutils", "os_disk_io_queue_length"]:
                target.append(formatter_str({
                    "zh": f"磁盘{device}的指标{item}超过阈值. ",
                    "en": f"The metric {item} of disk {device} exceeds the threshold. "
                }, color='red'))
                data_list = get_metric_sequence(item,
                                                instance,
                                                from_timestamp,
                                                to_timestamp,
                                                metric_filter)
                target.extend(data_list)

    else:
        if general_scene:
            target.append(formatter_title({
                "zh": f"{chr(index)}. 检查io时延是否异常",
                "en": f"{chr(index)}. Check whether io latency, usage, and io queue indicators are abnormal"
            }, level=4, color='black'))
            abnormal_res = get_metric_anomaly("os_disk_await", start_time, end_time, category="threshold")
            target.extend(abnormal_res)

        else:
            target.append(formatter_str({
                "zh": f"磁盘{device}的指标{METRIC_TRANSLATION.get(metric_name, metric_name)}超过阈值. ",
                "en": f"The metric {metric_name} of disk {device} exceeds the threshold. "
            }, color='red'))
            data_list = get_metric_sequence("os_disk_await",
                                            instance,
                                            from_timestamp,
                                            to_timestamp,
                                            metric_filter)
            target.extend(data_list)
        data_list = metric_diagnosis_detail(start_time, end_time, metric_name, instance, metric_filter)
        target.extend(data_list)

    return False, target


@pipeline_tools(
    name="rca_high_disk_usage",
    description="诊断磁盘使用率高的原因是否与数据库表空间膨胀、xlog堆积相关",
    params=[
        Param(name="metric_name",
              description="指标名称,可选范围=[opengauss_mount_usage, os_disk_usage]",
              param_type="str"),
        Param(name="start_time", description="开始时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="end_time", description="结束时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="metric_filter", description="指标过滤条件，要求格式为：device=xx,from_instance=*.*.*.*",
              param_type="str", required=False)
    ]
)
@validate_return_format2
def rca_high_disk_usage(metric_name, start_time, end_time, metric_filter):
    from_timestamp, to_timestamp = transfer_date_2_timestamp(start_time, end_time)
    metric_name = metric_name if metric_name in ["opengauss_mount_usage", "os_disk_usage"] else "os_disk_usage"
    _, raw_result = metric_diagnosis_raw(
        metric_name=metric_name,
        start_time=from_timestamp,
        end_time=to_timestamp,
        alarm_cause=["high_disk_usage"],
        metric_filter=metric_filter
    )
    if not raw_result:
        return False, [formatter_str({
            "zh": "无法获取磁盘详情. ",
            "en": "Failed to get the detail of disk. "
        })]

    flag = False
    target = generate_metric_diagnosis_output(raw_result, ["high_disk_usage"])
    if raw_result[1] != "Unknown" and "heavy_writing" in raw_result:
        flag = True
        insights = metric_diagnosis_insight(
            metric_name=metric_name,
            start_time=from_timestamp,
            end_time=to_timestamp,
            alarm_cause=["high_disk_usage"],
            metric_filter=metric_filter
        )
        for insight_key, values in insights.items():
            if "check_table_space" == insight_key:
                target.append(formatter_str({
                    "zh": "可能有异常的表如下所示: ",
                    "en": "The following table may be abnormal: "
                }, color='red'))

            if "check_temp_file_snapshot" == insight_key:
                target.append(formatter_str({
                    "zh": "存在临时文件，如下所示: ",
                    "en": "Temporary files exist, as shown below: "
                }))

            headers = list(values[0].keys())
            rows = [list(item.values()) for item in values]
            target.append(formatter_table(headers, rows))
            target.append(formatter_str("\n"))
    if raw_result[1] != "Unknown" and "high_xlog_count" in raw_result:
        xlog_margin_labels = raw_result[4].get('high_xlog_count')[0].get('labels')
        target.append(formatter_str({
            'zh': '对xlog异常进行诊断',
            'en': 'Locate the root cause of high_xlog_count'
        }, color='red'))
        _, xlog_margin_result = metric_diagnosis_raw(
            metric_name='xlog_margin',
            start_time=from_timestamp,
            end_time=to_timestamp,
            alarm_cause=["high_xlog_count"],
            metric_filter=json.dumps(xlog_margin_labels)
        )
        if not xlog_margin_result:
            return False, [formatter_str({
                "zh": "xlog异常的根因诊断失败，请从其他方面排查磁盘使用率高的根因 ",
                "en": "Failed to get the root cause of high_xlog_count, "
                      "please investigate the root cause from other aspects."
            })]
        flag = False
        metric_diagnosis_output = generate_metric_diagnosis_output(xlog_margin_result, ["high_xlog_count"])
        target.extend(metric_diagnosis_output)
    return flag, target


@pipeline_tools(
    name="rca_response_time",
    description="对数据库P80P95业务指标异常进行根因分析",
    params=[
        Param(name="metric_name",
              description="指标名称,可选范围=[statement_responsetime_percentile_p80, "
                          "statement_responsetime_percentile_p95]",
              param_type="str"),
        Param(name="start_time", description="开始时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="end_time", description="结束时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="metric_filter", description="指标过滤条件，要求格式为：key1=value1,key2=value2",
              param_type="str", required=False)
    ]
)
@validate_return_format2
def rca_response_time(metric_name, start_time, end_time, metric_filter):
    """
    alarm content: response_time_fluctuation_detector: The response time is abnormal.
    metric_filter: from_instance={ip}:{port},instance={deploy_ip}:{deploy_port},job=opengauss_exporter
    """
    from_timestamp, to_timestamp = transfer_date_2_timestamp(start_time, end_time)
    option = ["statement_responsetime_percentile_p80", "statement_responsetime_percentile_p95"]
    metric_name = metric_name if metric_name in option else option[0]

    reason_list = [
        'network_lag', 'process_cpu_usage', 'disk_sub_health', 'heavy_io', 'heavy_transaction', 'workload_rise',
        'heavy_sessions', 'slow_sql', 'thread_high_used_rate'
    ]
    _, raw_result = metric_diagnosis_raw(
        metric_name=metric_name,
        start_time=from_timestamp,
        end_time=to_timestamp,
        reason_name=reason_list,
        metric_filter=metric_filter
    )
    if not raw_result:
        return False, [formatter_str({
            "zh": "指标诊断失败，请从其他方面排查根因. ",
            "en": "Failed to metric_diagnosis, Please investigate the root cause from other aspects."
        })]

    flag = False
    target = generate_metric_diagnosis_output(raw_result, ["shift_response_time"])
    if raw_result[1] != "Unknown":
        flag = True
        insights = metric_diagnosis_insight(
            metric_name=metric_name,
            start_time=from_timestamp,
            end_time=to_timestamp,
            alarm_cause=["shift_response_time"],
            metric_filter=metric_filter
        )
        # the result of metric_diagnosis_insight is {}
        for insight_key, values in insights.items():
            if "check_table_space" == insight_key:
                target.append(formatter_str({
                    "zh": "可能有异常的表如下所示: ",
                    "en": "The following table may be abnormal: "
                }, color='red'))

            if "check_temp_file_snapshot" == insight_key:
                target.append(formatter_str({
                    "zh": "存在临时文件，如下所示: ",
                    "en": "Temporary files exist, as shown below: "
                }, color='red'))

            target.append(formatter_table(list(values[0].keys()), [list(item.values()) for item in values]))
            target.append(formatter_str("\n"))

    return flag, target


@pipeline_tools(
    name="rca_core_dump",
    description="检查Core dump的debug sql id和unique_sql_id",
    params=[
        Param(name="start_time", description="开始时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="end_time", description="结束时间，格式为%Y-%m-%d %H:%M:%S", param_type="str"),
        Param(name="metric_filter", description="指标过滤条件，要求格式为：key1=value1,key2=value2",
              param_type="str", required=False)
    ]
)
@validate_return_format2
def rca_core_dump(start_time, end_time, metric_filter):
    target = []
    from_timestamp, to_timestamp = transfer_date_2_timestamp(start_time, end_time)
    insights = metric_diagnosis_insight(
        metric_name="opengauss_log_ffic",
        start_time=from_timestamp,
        end_time=to_timestamp,
        alarm_cause=["core_dump"],
        metric_filter=metric_filter
    )

    if "check_core_sql_id" in insights:
        res = insights["check_core_sql_id"][0]
        target.append(formatter_str({
            "zh": "内核错误的sql_id如下: ",
            "en": "The following is the core dump sql_id: "
        }, color='red'))
        time = res["time"]
        res.pop("time")
        headers = sorted(list(res.keys()))
        rows = [[time] + [res[header] for header in headers]]
        target.append(formatter_table(["time"] + headers, rows))
        target.append(formatter_str("\n"))
    else:
        target.append(formatter_str({
            "zh": "发生内核错误, 但是不存在debug_sql_id和unique_sql_id, 或者sql_id为0",
            "en": "Core dump occurred, but debug_sql_id and unique_sql_id do not exist, or sql_id is 0"
        }))

    return True, target