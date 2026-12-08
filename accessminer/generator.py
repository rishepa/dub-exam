"""Генератор детерминированного синтетического датасета.

Реализуй функции по контракту из SPEC.md. Только stdlib, только `random.Random(seed)`.
Пишет CSV (имена из `model.CSV_FILES`) в заданный каталог. Все id — явные, сквозные.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import random
from typing import Any

from .model import CSV_FILES, TABLES

# Наборы данных для разных проверок. Профиль меняет только сюжеты и масштаб:
# системы и справочник прав общие, поэтому отчёты сопоставимы между наборами.
SCENARIOS: dict[str, dict[str, Any]] = {
    "demo": {
        "label": "Полный демо-набор",
        "description": "Все сюжеты из SPEC.md: мёртвые выдачи, SoD, роли-близнецы, уволенные.",
        "users": 2500,
        "dead_rate": 0.40,
        "terminated": 50,
        "active_terminated": 10,
        "role_target": 2800,
        "twin_variants": 8,
        "sod_per_pair": 1,
        "outlier_rights": 31,
        "thirteen_users": 2,
        "noise_max": 3,
        "exception_count": 7,
        "exception_issues": True,
        "activity_choices": (0.05, 0.15, 0.30, 0.50, 0.70, 0.90),
    },
    "clean": {
        "label": "Чистый старт",
        "description": (
            "Нет мёртвых выдач, конфликтов SoD, уволенных с активными "
            "учётками и отклонений от группы."
        ),
        "users": 120,
        "dead_rate": 0.0,
        "terminated": 0,
        "active_terminated": 0,
        "role_target": 25,
        "twin_variants": 1,
        "sod_per_pair": 0,
        "outlier_rights": 0,
        "thirteen_users": 0,
        "noise_max": 0,
        "exception_count": 3,
        "exception_issues": False,
        "activity_choices": (0.85, 0.95),
    },
    "dead": {
        "label": "Мёртвые права",
        "description": (
            "85% выдач без использования, уволенные сотрудники с активными "
            "учётками, роли-близнецы."
        ),
        "users": 300,
        "dead_rate": 0.85,
        "terminated": 80,
        "active_terminated": 25,
        "role_target": 1500,
        "twin_variants": 8,
        "sod_per_pair": 1,
        "outlier_rights": 31,
        "thirteen_users": 2,
        "noise_max": 3,
        "exception_count": 12,
        "exception_issues": True,
        "activity_choices": (0.02, 0.05, 0.10),
    },
    "sod": {
        "label": "Конфликты SoD",
        "description": (
            "Девять нарушений разделения обязанностей, выбивающийся "
            "бухгалтер и расширенные наборы прав."
        ),
        "users": 200,
        "dead_rate": 0.25,
        "terminated": 12,
        "active_terminated": 4,
        "role_target": 800,
        "twin_variants": 3,
        "sod_per_pair": 3,
        "outlier_rights": 41,
        "thirteen_users": 4,
        "noise_max": 3,
        "exception_count": 10,
        "exception_issues": True,
        "activity_choices": (0.05, 0.15, 0.30, 0.50, 0.70, 0.90),
    },
}


def generate(
    directory: str,
    seed: int = 20261204,
    num_users: int | None = None,
    *,
    scenario: str = "demo",
) -> dict[str, Any]:
    """Сгенерировать полный датасет в `directory` и вернуть summary.

    Summary должен содержать как минимум ключи:
      counts: dict таблица->число строк
      num_users, num_systems, num_entitlements, num_assignments, num_roles,
      dead_access_rate (float 0..1), outlier (dict с информацией о выбивающемся сотруднике).

    Заложенные сюжеты и целевые числа — в SPEC.md. Реализовать ВСЕ.
    `scenario` выбирает профиль из SCENARIOS: demo, clean, dead, sod.
    """
    if scenario not in SCENARIOS:
        raise ValueError(
            f"неизвестный сценарий: {scenario}; допустимо {sorted(SCENARIOS)}"
        )
    profile = SCENARIOS[scenario]
    if num_users is None:
        num_users = int(profile["users"])
    rng = random.Random(seed)
    os.makedirs(directory, exist_ok=True)
    if num_users < 0:
        raise ValueError("num_users не может быть отрицательным")

    # --- Справочники систем -------------------------------------------------
    SYSTEMS = [
        (1, "Active Directory", "directory"),
        (2, "SAP ERP", "erp"),
        (3, "1С:Бухгалтерия", "accounting"),
        (4, "Битрикс24", "crm"),
        (5, "Salesforce CRM", "crm"),
        (6, "AWS Console", "cloud"),
        (7, "HR-система", "hr"),
        (8, "Jira", "tracker"),
        (9, "GitLab", "dev"),
        (10, "Confluence", "wiki"),
        (11, "Банк-клиент", "banking"),
        (12, "ЭДО/Диадок", "edo"),
    ]
    AD, SAP, ONE_C, BITRIX, SF, AWS, HR = 1, 2, 3, 4, 5, 6, 7
    JIRA, GITLAB, CONFLUENCE, BANK, EDO = 8, 9, 10, 11, 12

    # (code, name, type, criticality).  Всего ровно 140 прав (11-12 на систему).
    ENT_SPECS: dict[int, list[tuple[str, str, str, str]]] = {
        AD: [
            ("AD_USER_CREATE", "Создание пользователя", "permission", "high"),
            ("AD_PASS_RESET", "Сброс пароля", "permission", "high"),
            ("AD_GROUP_MANAGE", "Управление группами", "group", "high"),
            ("AD_COMPUTER_JOIN", "Ввод компьютера в домен", "permission", "medium"),
            ("AD_OU_READ", "Чтение структуры OU", "permission", "low"),
            ("AD_ACCOUNT_DISABLE", "Блокировка учётной записи", "permission", "high"),
            ("AD_GPO_EDIT", "Редактирование групповых политик", "group", "high"),
            ("AD_PRINT_MANAGE", "Управление принтерами", "group", "low"),
            ("AD_FILE_SHARE", "Доступ к файловым ресурсам", "group", "medium"),
            ("AD_VPN_ACCESS", "Доступ к VPN", "group", "medium"),
            ("AD_HELPDESK", "Роль службы поддержки", "role", "medium"),
            ("AD_SCHEMA_READ", "Чтение схемы каталога", "permission", "low"),
        ],
        SAP: [
            ("SAP_VENDOR_CREATE", "Создание контрагента", "permission", "high"),
            ("SAP_VENDOR_VIEW", "Просмотр контрагентов", "permission", "low"),
            ("SAP_INVOICE_POST", "Проведение счетов", "permission", "medium"),
            ("SAP_PAYMENT_RUN", "Запуск платежного прогона", "permission", "high"),
            ("SAP_GL_POST", "Проводки в главной книге", "permission", "medium"),
            ("SAP_COST_CENTER", "Управление центрами затрат", "permission", "medium"),
            ("SAP_PURCHASE_ORDER", "Создание заказов на закупку", "permission", "medium"),
            ("SAP_MATERIAL_VIEW", "Просмотр материалов", "permission", "low"),
            ("SAP_USER_ADMIN", "Администрирование пользователей", "permission", "high"),
            ("SAP_REPORT_EXPORT", "Экспорт отчетов", "permission", "low"),
            ("SAP_MASTER_DATA", "Изменение мастер-данных", "permission", "high"),
            ("SAP_PRICE_APPROVE", "Утверждение цен", "permission", "high"),
        ],
        ONE_C: [
            ("1C_POST", "Проведение документов", "permission", "medium"),
            ("1C_REPORT", "Формирование отчетов", "permission", "low"),
            ("1C_BANK_EXCHANGE", "Обмен с банком", "permission", "high"),
            ("1C_SALARY", "Расчет зарплаты", "permission", "high"),
            ("1C_INVENTORY", "Учет товаров", "permission", "medium"),
            ("1C_FIXED_ASSETS", "Учет основных средств", "permission", "medium"),
            ("1C_TAX_REPORT", "Налоговая отчетность", "permission", "high"),
            ("1C_ADMIN", "Администратор 1С", "role", "high"),
            ("1C_CONTRAGENT", "Создание контрагентов", "permission", "medium"),
            ("1C_DOC_DELETE", "Удаление документов", "permission", "high"),
            ("1C_PRICE_EDIT", "Изменение цен", "permission", "medium"),
            ("1C_EXPORT", "Выгрузка данных", "permission", "low"),
        ],
        BITRIX: [
            ("BITRIX_CRM", "Доступ к CRM", "group", "low"),
            ("BITRIX_DEAL_EDIT", "Редактирование сделок", "permission", "medium"),
            ("BITRIX_CONTACT_EXPORT", "Экспорт контактов", "permission", "medium"),
            ("BITRIX_TASK_MANAGE", "Управление задачами", "group", "low"),
            ("BITRIX_ADMIN", "Администратор портала", "role", "high"),
            ("BITRIX_BILLING", "Доступ к биллингу", "permission", "high"),
            ("BITRIX_WORKFLOW", "Настройка бизнес-процессов", "permission", "medium"),
            ("BITRIX_TELEPHONY", "Доступ к телефонии", "group", "medium"),
            ("BITRIX_SITE_EDIT", "Редактирование сайта", "permission", "medium"),
            ("BITRIX_DOC_ACCESS", "Доступ к документам", "group", "low"),
            ("BITRIX_ANALYTICS", "Просмотр аналитики", "permission", "low"),
            ("BITRIX_USER_ADD", "Добавление пользователей", "permission", "medium"),
        ],
        SF: [
            ("SF_ACCOUNT_VIEW", "Просмотр клиентов", "permission", "low"),
            ("SF_ACCOUNT_EDIT", "Редактирование клиентов", "permission", "medium"),
            ("SF_OPPORTUNITY_EDIT", "Управление сделками", "permission", "medium"),
            ("SF_REPORT_EXPORT", "Экспорт отчетов", "permission", "medium"),
            ("SF_ADMIN", "Администратор Salesforce", "role", "high"),
            ("SF_PRICE_APPROVE", "Утверждение скидок", "permission", "high"),
            ("SF_CAMPAIGN_MANAGE", "Управление кампаниями", "permission", "medium"),
            ("SF_LEAD_CONVERT", "Конвертация лидов", "permission", "low"),
            ("SF_DATA_IMPORT", "Импорт данных", "permission", "medium"),
            ("SF_DASHBOARD", "Настройка дашбордов", "permission", "low"),
            ("SF_API_ACCESS", "Доступ к API", "permission", "high"),
            ("SF_DELETE", "Удаление записей", "permission", "high"),
        ],
        AWS: [
            ("AWS_EC2_READ", "Просмотр EC2", "permission", "low"),
            ("AWS_EC2_MANAGE", "Управление EC2", "permission", "high"),
            ("AWS_S3_READ", "Чтение S3", "permission", "low"),
            ("AWS_S3_WRITE", "Запись в S3", "permission", "medium"),
            ("AWS_IAM_ADMIN", "Администрирование IAM", "permission", "high"),
            ("AWS_RDS_MANAGE", "Управление RDS", "permission", "high"),
            ("AWS_BILLING", "Доступ к биллингу", "permission", "medium"),
            ("AWS_CLOUDTRAIL", "Просмотр CloudTrail", "permission", "low"),
            ("AWS_LAMBDA_DEPLOY", "Деплой Lambda", "permission", "medium"),
            ("AWS_SECRETS", "Доступ к секретам", "permission", "high"),
            ("AWS_CONSOLE", "Вход в консоль", "group", "low"),
            ("AWS_SUPPORT", "Обращения в поддержку", "permission", "low"),
        ],
        HR: [
            ("HR_EMPLOYEE_VIEW", "Просмотр карточек сотрудников", "permission", "low"),
            ("HR_EMPLOYEE_EDIT", "Редактирование карточек", "permission", "medium"),
            ("HR_HIRE", "Прием сотрудников", "permission", "high"),
            ("HR_FIRE", "Увольнение сотрудников", "permission", "high"),
            ("HR_SALARY_VIEW", "Просмотр зарплат", "permission", "high"),
            ("HR_SALARY_EDIT", "Изменение зарплат", "permission", "high"),
            ("HR_REPORT", "Формирование отчетов", "permission", "low"),
            ("HR_ADMIN", "Администратор HR-системы", "role", "high"),
            ("HR_TIMESHEET", "Учет рабочего времени", "permission", "medium"),
            ("HR_VACATION", "Управление отпусками", "permission", "medium"),
            ("HR_EXPORT", "Экспорт данных", "permission", "medium"),
        ],
        JIRA: [
            ("JIRA_ADMIN", "Администратор", "role", "high"),
            ("JIRA_BILLING", "Доступ к биллингу", "permission", "high"),
            ("JIRA_ISSUE_CREATE", "Создание задач", "permission", "low"),
            ("JIRA_ISSUE_EDIT", "Редактирование задач", "permission", "low"),
            ("JIRA_PROJECT_ADMIN", "Администрирование проекта", "role", "medium"),
            ("JIRA_WORKFLOW_EDIT", "Редактирование workflow", "permission", "high"),
            ("JIRA_USER_MANAGE", "Управление пользователями", "permission", "high"),
            ("JIRA_REPORT_VIEW", "Просмотр отчетов", "permission", "low"),
            ("JIRA_BOARD_MANAGE", "Управление досками", "permission", "medium"),
            ("JIRA_PLUGIN_MANAGE", "Управление плагинами", "permission", "high"),
            ("JIRA_JQL_EXPORT", "Экспорт через JQL", "permission", "low"),
            ("JIRA_COMMENT_ADMIN", "Модерация комментариев", "permission", "low"),
        ],
        GITLAB: [
            ("GITLAB_READ", "Чтение репозиториев", "group", "low"),
            ("GITLAB_PUSH", "Отправка коммитов", "permission", "medium"),
            ("GITLAB_MERGE", "Слияние веток", "permission", "medium"),
            ("GITLAB_MAINTAINER", "Роль maintainer", "role", "medium"),
            ("GITLAB_OWNER", "Роль owner", "role", "high"),
            ("GITLAB_CI_EDIT", "Редактирование CI/CD", "permission", "medium"),
            ("GITLAB_SECRETS", "Управление секретами", "permission", "high"),
            ("GITLAB_USER_ADMIN", "Администрирование пользователей", "permission", "high"),
            ("GITLAB_PROJECT_CREATE", "Создание проектов", "permission", "medium"),
            ("GITLAB_PIPELINE_RUN", "Запуск пайплайнов", "permission", "low"),
            ("GITLAB_REGISTRY", "Доступ к реестру образов", "group", "medium"),
            ("GITLAB_AUDIT", "Просмотр аудита", "permission", "low"),
        ],
        CONFLUENCE: [
            ("CONF_READ", "Чтение пространств", "group", "low"),
            ("CONF_EDIT", "Редактирование страниц", "permission", "low"),
            ("CONF_SPACE_ADMIN", "Администрирование пространства", "role", "medium"),
            ("CONF_ADMIN", "Администратор Confluence", "role", "high"),
            ("CONF_EXPORT", "Экспорт страниц", "permission", "low"),
            ("CONF_ATTACHMENT", "Управление вложениями", "permission", "low"),
            ("CONF_MACRO", "Редактирование макросов", "permission", "medium"),
            ("CONF_USER_MANAGE", "Управление пользователями", "permission", "high"),
            ("CONF_TEMPLATE", "Управление шаблонами", "permission", "low"),
            ("CONF_RESTRICT", "Управление ограничениями", "permission", "medium"),
            ("CONF_AUDIT", "Просмотр аудита", "permission", "low"),
        ],
        BANK: [
            ("BANK_PAY_APPROVE", "Подтверждение платежа", "permission", "high"),
            ("BANK_PAY_CREATE", "Создание платежа", "permission", "high"),
            ("BANK_STATEMENT", "Просмотр выписки", "permission", "low"),
            ("BANK_ACCOUNT_VIEW", "Просмотр счетов", "permission", "low"),
            ("BANK_ACCOUNT_EDIT", "Изменение реквизитов счета", "permission", "high"),
            ("BANK_CURRENCY", "Валютные операции", "permission", "medium"),
            ("BANK_ADMIN", "Администратор банк-клиента", "role", "high"),
            ("BANK_EXPORT", "Экспорт платежей", "permission", "medium"),
            ("BANK_TEMPLATE", "Управление шаблонами платежей", "permission", "medium"),
            ("BANK_LIMIT", "Изменение лимитов", "permission", "high"),
            ("BANK_REPORT", "Формирование отчетов", "permission", "low"),
        ],
        EDO: [
            ("EDO_SEND", "Отправка документов", "permission", "low"),
            ("EDO_SIGN", "Подписание документов", "permission", "high"),
            ("EDO_RECEIVE", "Прием документов", "permission", "low"),
            ("EDO_ADMIN", "Администратор ЭДО", "role", "high"),
            ("EDO_TEMPLATE", "Управление шаблонами", "permission", "medium"),
            ("EDO_COUNTERPARTY", "Управление контрагентами", "permission", "medium"),
            ("EDO_ARCHIVE", "Доступ к архиву", "permission", "low"),
            ("EDO_ROUTE", "Настройка маршрутов", "permission", "medium"),
            ("EDO_EXPORT", "Экспорт документов", "permission", "medium"),
            ("EDO_DELETE", "Удаление документов", "permission", "high"),
            ("EDO_REPORT", "Просмотр отчетов", "permission", "low"),
        ],
    }

    SOD_CODES = {
        "SAP_VENDOR_CREATE", "BANK_PAY_APPROVE",
        "AD_USER_CREATE", "AD_PASS_RESET",
        "JIRA_ADMIN", "JIRA_BILLING",
    }

    # --- Подразделения ------------------------------------------------------
    DEPARTMENTS = [
        ("ИТ", "IT", 420),
        ("Продажи", "SALES", 380),
        ("HR", "HR", 140),
        ("Юристы", "LEGAL", 110),
        ("Логистика", "LOGISTICS", 200),
        ("Финансы", "FINANCE", 260),
        ("Маркетинг", "MARKETING", 180),
        ("Безопасность", "SECURITY", 120),
        ("Снабжение", "SUPPLY", 160),
        ("Производство", "PRODUCTION", 300),
        ("АХО", "AHO", 196),
        ("Бухгалтерия", "ACCOUNTING", 34),
    ]
    DEPT_NAMES = [d for d, _, _ in DEPARTMENTS]
    DEPT_CODES = {d: c for d, c, _ in DEPARTMENTS}

    DEPT_SYSTEMS = {
        "ИТ": [AD, JIRA, GITLAB, AWS],
        "Продажи": [AD, BITRIX, SF, JIRA],
        "HR": [AD, HR, ONE_C, BITRIX],
        "Юристы": [AD, EDO, CONFLUENCE, ONE_C],
        "Логистика": [AD, ONE_C, EDO, BITRIX],
        "Финансы": [AD, ONE_C, SAP, BANK],
        "Маркетинг": [AD, BITRIX, SF, CONFLUENCE],
        "Безопасность": [AD, AWS, JIRA, GITLAB],
        "Снабжение": [AD, ONE_C, SAP, EDO],
        "Производство": [AD, ONE_C, JIRA, BITRIX],
        "АХО": [AD, ONE_C, BITRIX, EDO],
        "Бухгалтерия": [AD, ONE_C, SAP, BANK],
    }

    TITLES = {
        "ИТ": ["Инженер", "Старший инженер", "Системный администратор", "Руководитель отдела"],
        "Продажи": ["Менеджер по продажам", "Старший менеджер", "Аккаунт-менеджер", "Руководитель отдела"],
        "HR": ["Специалист по персоналу", "Рекрутер", "HR-менеджер", "Руководитель отдела"],
        "Юристы": ["Юрист", "Старший юрист", "Ведущий юрист", "Руководитель отдела"],
        "Логистика": ["Логист", "Старший логист", "Диспетчер", "Руководитель отдела"],
        "Финансы": ["Финансовый аналитик", "Экономист", "Старший финансист", "Руководитель отдела"],
        "Маркетинг": ["Маркетолог", "Старший маркетолог", "Специалист по рекламе", "Руководитель отдела"],
        "Безопасность": ["Специалист по ИБ", "Старший специалист по ИБ", "Аналитик SOC", "Руководитель отдела"],
        "Снабжение": ["Специалист по закупкам", "Старший закупщик", "Логист-закупщик", "Руководитель отдела"],
        "Производство": ["Инженер-технолог", "Мастер участка", "Начальник цеха", "Руководитель отдела"],
        "АХО": ["Специалист АХО", "Старший специалист АХО", "Администратор", "Руководитель отдела"],
        "Бухгалтерия": ["Бухгалтер"],
    }

    BRANCHES = ["Москва", "СПб", "Казань", "Новосибирск"]

    SURNAMES = [
        "Иванов", "Смирнов", "Кузнецов", "Попов", "Васильев", "Петров", "Соколов",
        "Михайлов", "Новиков", "Фёдоров", "Морозов", "Волков", "Алексеев", "Лебедев",
        "Семёнов", "Егоров", "Павлов", "Козлов", "Степанов", "Николаев", "Орлов",
        "Андреев", "Макаров", "Никитин", "Захаров", "Зайцев", "Соловьёв", "Борисов",
        "Яковлев", "Григорьев", "Романов", "Воробьёв", "Сергеев", "Кузьмин", "Фролов",
        "Александров", "Дмитриев", "Королёв", "Гусев", "Киселёв", "Ильин", "Максимов",
        "Поляков", "Сорокин", "Виноградов", "Ковалёв", "Белов", "Медведев", "Антонов",
        "Тарасов",
    ]
    FIRST_NAMES = [
        "Александр", "Алексей", "Андрей", "Антон", "Артём", "Борис", "Вадим",
        "Василий", "Виктор", "Владимир", "Григорий", "Денис", "Дмитрий", "Евгений",
        "Егор", "Иван", "Игорь", "Илья", "Кирилл", "Константин", "Максим", "Михаил",
        "Никита", "Николай", "Олег", "Павел", "Пётр", "Роман", "Сергей", "Станислав",
        "Степан", "Тимофей", "Фёдор", "Юрий", "Ярослав", "Анна", "Елена", "Ольга",
        "Татьяна", "Наталья", "Мария", "Ирина", "Светлана", "Екатерина", "Юлия",
        "Ксения", "Дарья", "Алина", "Вера", "Полина",
    ]

    _TRANSLIT = {
        "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
        "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
        "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
        "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch",
        "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    }

    def translit(text: str) -> str:
        return "".join(_TRANSLIT.get(ch, ch) for ch in text.lower())

    def rand_date(year_lo: int = 2010, year_hi: int = 2025) -> str:
        year = rng.randint(year_lo, year_hi)
        month = rng.randint(1, 12)
        day = rng.randint(1, 28)
        return f"{year:04d}-{month:02d}-{day:02d}"

    def title_level(title: str) -> int:
        if "Руководитель" in title or "Начальник" in title:
            return 2
        if "Старший" in title or "Ведущий" in title:
            return 1
        return 0

    # --- Systems ------------------------------------------------------------
    systems: list[list[Any]] = [[sid, name, kind] for sid, name, kind in SYSTEMS]

    # --- Entitlements -------------------------------------------------------
    entitlements: list[list[Any]] = []
    ent_id_by_code: dict[str, int] = {}
    ent_system: dict[int, int] = {}
    ent_code: dict[int, str] = {}
    for sid, _name, _kind in SYSTEMS:
        for code, ename, etype, criticality in ENT_SPECS[sid]:
            eid = len(entitlements) + 1
            entitlements.append([eid, sid, code, ename, etype, criticality])
            ent_id_by_code[code] = eid
            ent_system[eid] = sid
            ent_code[eid] = code

    # Пул прав отдела: только права из релевантных систем, минус SoD-пары.
    dept_pools: dict[str, list[int]] = {}
    for dept in DEPT_NAMES:
        pool: list[int] = []
        for eid in sorted(ent_system):
            if ent_system[eid] in DEPT_SYSTEMS[dept] and ent_code[eid] not in SOD_CODES:
                pool.append(eid)
        dept_pools[dept] = sorted(set(pool))
    accounting_pool = dept_pools["Бухгалтерия"]

    # --- Users --------------------------------------------------------------
    # Точные размеры отделов; Бухгалтерия всегда 34 (или меньше при малом N).
    acct_count = min(34, num_users)
    remaining = num_users - acct_count
    other_depts = [(d, w) for d, _, w in DEPARTMENTS if d != "Бухгалтерия"]
    total_weight = sum(w for _, w in other_depts)
    dept_counts: dict[str, int] = {d: 0 for d in DEPT_NAMES}
    dept_counts["Бухгалтерия"] = acct_count
    assigned = 0
    for dept, weight in other_depts:
        n = (remaining * weight) // total_weight
        dept_counts[dept] = n
        assigned += n
    leftover = remaining - assigned
    for dept, _weight in other_depts:
        if leftover <= 0:
            break
        dept_counts[dept] += 1
        leftover -= 1

    users: list[list[Any]] = []
    dept_user_ids: dict[str, list[int]] = {d: [] for d in DEPT_NAMES}
    for dept in DEPT_NAMES:
        for _ in range(dept_counts[dept]):
            uid = len(users) + 1
            surname = rng.choice(SURNAMES)
            first = rng.choice(FIRST_NAMES)
            name = f"{surname} {first[0]}."
            if dept == "Бухгалтерия":
                title = "Бухгалтер"
            else:
                title = rng.choice(TITLES[dept])
            branch = rng.choice(BRANCHES)
            hire_date = rand_date(2010, 2025)
            users.append([uid, name, dept, title, branch, None, "active", hire_date])
            dept_user_ids[dept].append(uid)

    # Пул ФИО маленький, поэтому в демо-данных встречаются тёзки. Для однозначности
    # отчётов повторяющиеся имена получают числовой суффикс: «Иванов И. (2)».
    name_seen: dict[str, int] = {}
    for u in users:
        base_name = u[1]
        name_seen[base_name] = name_seen.get(base_name, 0) + 1
        if name_seen[base_name] > 1:
            u[1] = f"{base_name} ({name_seen[base_name]})"

    user_by_id: dict[int, list[Any]] = {u[0]: u for u in users}

    # Уволенные — только среди не-бухгалтерии (чтобы сюжет 34 сохранялся).
    non_accounting_ids = [
        u[0] for u in users if u[2] != "Бухгалтерия"
    ]
    terminated_target = int(profile["terminated"])
    terminated_count = (
        terminated_target if len(non_accounting_ids) >= terminated_target else 0
    )
    terminated_ids = set(rng.sample(non_accounting_ids, terminated_count)) if terminated_count else set()
    for uid in terminated_ids:
        user_by_id[uid][6] = "terminated"

    # Руководители — только внутри своего отдела.
    for ids in dept_user_ids.values():
        if not ids:
            continue
        active_ids = [uid for uid in ids if user_by_id[uid][6] == "active"]
        head = active_ids[0] if active_ids else ids[0]
        for uid in ids:
            if uid == head:
                user_by_id[uid][5] = None
            elif rng.random() < 0.7:
                user_by_id[uid][5] = head
            else:
                user_by_id[uid][5] = None

    # У части уволенных одна учётка остаётся активной.
    special_active_terminated = set(
        rng.sample(
            sorted(terminated_ids),
            min(int(profile["active_terminated"]), len(terminated_ids)),
        )
    ) if terminated_ids else set()

    # --- SoD-нарушители -----------------------------------------------------
    sod_pairs = [
        (("Финансы", "Снабжение"), ("SAP_VENDOR_CREATE", "BANK_PAY_APPROVE"), True),
        (("ИТ", "Безопасность"), ("AD_USER_CREATE", "AD_PASS_RESET"), False),
        (("ИТ", "Безопасность", "Производство"), ("JIRA_ADMIN", "JIRA_BILLING"), False),
    ]
    used_violators: set[int] = set()

    def pick_active(dept: str, exclude: set[int], junior: bool = False) -> int | None:
        for uid in dept_user_ids.get(dept, []):
            if uid in exclude:
                continue
            u = user_by_id[uid]
            if u[6] != "active":
                continue
            if junior and ("Руководитель" in u[3] or "Начальник" in u[3]):
                continue
            return uid
        return None

    def pick_violator(
        departments: tuple[str, ...], junior_first: bool, index: int
    ) -> int | None:
        if index == 0 and junior_first:
            found = pick_active(departments[0], used_violators, junior=True)
            if found is not None:
                return found
        found = pick_active(departments[0], used_violators)
        if found is not None:
            return found
        for dept in departments[1:]:
            found = pick_active(dept, used_violators)
            if found is not None:
                return found
        return None

    extra_by_uid: dict[int, list[int]] = {}
    for departments, codes, junior_first in sod_pairs:
        for index in range(int(profile["sod_per_pair"])):
            violator_id = pick_violator(departments, junior_first, index)
            if violator_id is None:
                break
            used_violators.add(violator_id)
            extra_by_uid[violator_id] = [ent_id_by_code[code] for code in codes]

    required_systems_by_uid: dict[int, set[int]] = {}
    for uid, eids in extra_by_uid.items():
        required_systems_by_uid[uid] = {ent_system[eid] for eid in eids}

    # --- Accounts -----------------------------------------------------------
    accounts: list[list[Any]] = []
    user_systems: dict[int, set[int]] = {u[0]: set() for u in users}
    user_sys_account: dict[tuple[int, int], int] = {}

    for u in users:
        uid = u[0]
        dept = u[2]
        status = u[6]
        if dept == "Бухгалтерия":
            sys_list = [AD, ONE_C, SAP, BANK]
        else:
            # У всех сотрудников отдела — одни и те же системы: это даёт
            # роль-майнингу чистые частые наборы. SoD-нарушителям добавляем
            # требуемые системы (обычно они уже входят в набор отдела).
            sys_list = sorted(set(DEPT_SYSTEMS[dept]) | required_systems_by_uid.get(uid, set()))

        # Страховка: AD всегда есть.
        if AD not in sys_list:
            sys_list = [AD] + sys_list
        sys_list = sorted(set(sys_list))

        surname = u[1].split()[0]
        login_base = translit(surname)
        for sid in sys_list:
            aid = len(accounts) + 1
            if status == "terminated":
                acc_status = "active" if (uid in special_active_terminated and sid == sys_list[0]) else "disabled"
            else:
                acc_status = "active"
            accounts.append([aid, sid, uid, f"{login_base}_{uid}", acc_status])
            user_systems[uid].add(sid)
            user_sys_account[(uid, sid)] = aid

    # --- Accounting outlier / 13-rights users -------------------------------
    accounting_uids = list(dept_user_ids.get("Бухгалтерия", []))
    base_accounting: list[int] = rng.sample(accounting_pool, min(12, len(accounting_pool)))
    extra_candidates = [eid for eid in accounting_pool if eid not in set(base_accounting)]

    outlier_uid: int | None = None
    outlier_rights: list[int] = []
    thirteen_uids: set[int] = set()
    thirteen_extra: dict[int, int] = {}

    if accounting_uids and int(profile["outlier_rights"]) > 0:
        outlier_uid = rng.choice(accounting_uids)
        thirteen_pool = [uid for uid in accounting_uids if uid != outlier_uid]
        thirteen_uids = set(
            rng.sample(
                thirteen_pool,
                min(int(profile["thirteen_users"]), len(thirteen_pool)),
            )
        )
        picks = rng.sample(extra_candidates, min(len(thirteen_uids), len(extra_candidates)))
        for uid, eid in zip(sorted(thirteen_uids), picks, strict=True):
            thirteen_extra[uid] = eid
        outlier_rights = rng.sample(
            accounting_pool,
            min(int(profile["outlier_rights"]), len(accounting_pool)),
        )

    # --- Shared (department, title) templates ------------------------------
    # Общий набор прав для каждой группы «отдел + должность»: именно это даёт
    # роль-майнингу частые наборы с высоким покрытием. Индивидуальный шум —
    # отдельно, в цикле ниже.
    group_base: dict[tuple[str, str], list[int]] = {}
    for dept in DEPT_NAMES:
        if dept == "Бухгалтерия":
            continue
        pool = dept_pools[dept]
        for title in TITLES[dept]:
            base_n = min(4 + title_level(title), len(pool))
            group_base[(dept, title)] = sorted(rng.sample(pool, base_n))

    # --- Assignments --------------------------------------------------------
    assignments: list[list[Any]] = []
    SOURCES = ["direct", "request", "onboarding", "migration", "access_review"]

    for u in users:
        uid = u[0]
        dept = u[2]
        title = u[3]
        sysmap = {sid: user_sys_account[(uid, sid)] for sid in user_systems[uid]}

        if dept == "Бухгалтерия":
            if uid == outlier_uid:
                chosen = list(outlier_rights)
            elif uid in thirteen_uids:
                chosen = list(base_accounting) + [thirteen_extra[uid]]
            else:
                chosen = list(base_accounting)
        else:
            pool = [eid for eid in dept_pools[dept] if ent_system[eid] in sysmap]
            base = group_base[(dept, title)]
            base_set = set(base)
            remaining_pool = [eid for eid in pool if eid not in base_set]
            noise_n = min(rng.randint(0, int(profile["noise_max"])), len(remaining_pool))
            noise = rng.sample(remaining_pool, noise_n) if noise_n else []
            chosen = list(base) + list(noise)

        for eid in chosen:
            sid = ent_system[eid]
            aid = sysmap[sid]
            assignments.append([
                len(assignments) + 1,
                aid,
                eid,
                rand_date(2021, 2025),
                rng.choice(SOURCES),
            ])

        # Явные SoD-пары (эти права исключены из общих пулов).
        for eid in extra_by_uid.get(uid, []):
            sid = ent_system[eid]
            aid = sysmap[sid]
            assignments.append([
                len(assignments) + 1,
                aid,
                eid,
                rand_date(2022, 2025),
                "direct",
            ])

    # --- Dead access: ровно ~40% назначений без usage events ---------------
    total_assignments = len(assignments)
    dead_target = int(round(total_assignments * float(profile["dead_rate"])))
    dead_indices = set(rng.sample(range(total_assignments), dead_target)) if total_assignments else set()

    MONTHS = ["2025-12"] + [f"2026-{m:02d}" for m in range(1, 12)]

    usage_events: list[list[Any]] = []
    for idx, row in enumerate(assignments):
        if idx in dead_indices:
            continue
        account_id = row[1]
        entitlement_id = row[2]
        activity = rng.choice(tuple(profile["activity_choices"]))
        month_counts: list[int] = []
        for _month in MONTHS:
            if rng.random() < activity:
                month_counts.append(rng.randint(1, 20))
            else:
                month_counts.append(0)
        last_used = ""
        for month, cnt in zip(MONTHS, month_counts, strict=True):
            if cnt > 0:
                last_used = f"{month}-01"
        for month, cnt in zip(MONTHS, month_counts, strict=True):
            usage_events.append([
                len(usage_events) + 1,
                account_id,
                entitlement_id,
                month,
                cnt,
                last_used,
            ])

    # --- Roles --------------------------------------------------------------
    active_by_dept: dict[str, list[int]] = {}
    for dept, ids in dept_user_ids.items():
        active_by_dept[dept] = [uid for uid in ids if user_by_id[uid][6] == "active"]

    roles: list[list[Any]] = []
    base_role_by_dept: dict[str, int] = {}
    for dept in DEPT_NAMES:
        code = DEPT_CODES[dept]
        owners = active_by_dept[dept] or dept_user_ids[dept]
        owner = owners[0] if owners else (users[0][0] if users else None)
        rid = len(roles) + 1
        roles.append([rid, f"ROLE_{code}_BASE", f"Базовая роль отдела {dept}", owner])
        base_role_by_dept[dept] = rid
        for n in range(2, 2 + int(profile["twin_variants"])):
            roles.append([
                len(roles) + 1,
                f"ROLE_{code}_BASE_{n}",
                f"Близнец базовой роли отдела {dept} (вариант {n})",
                rng.choice(owners) if owners else None,
            ])

    # Ровно одна ROLE_TMP_2_OLD.
    tmp_owner = None
    for dept in DEPT_NAMES:
        owners = active_by_dept[dept] or dept_user_ids[dept]
        if owners:
            tmp_owner = owners[0]
            break
    roles.append([
        len(roles) + 1,
        "ROLE_TMP_2_OLD",
        "Устаревшая временная роль, требует пересмотра",
        tmp_owner,
    ])

    legacy_index = 0
    legacy_counters: dict[str, int] = {dept: 0 for dept in DEPT_NAMES}
    while len(roles) < int(profile["role_target"]):
        dept = DEPT_NAMES[legacy_index % len(DEPT_NAMES)]
        legacy_counters[dept] += 1
        owners = active_by_dept[dept] or dept_user_ids[dept]
        roles.append([
            len(roles) + 1,
            f"ROLE_{DEPT_CODES[dept]}_LEGACY_{legacy_counters[dept]}",
            f"Легаси-дубль роли отдела {dept}",
            rng.choice(owners) if owners else None,
        ])
        legacy_index += 1

    # --- Role assignments: каждому активному — базовая роль отдела ---------
    role_assignments: list[list[Any]] = []
    for u in users:
        if u[6] != "active":
            continue
        dept = u[2]
        role_assignments.append([
            len(role_assignments) + 1,
            u[0],
            base_role_by_dept[dept],
            rand_date(2021, 2025),
        ])

    # --- Exceptions ---------------------------------------------------------
    active_user_ids = [u[0] for u in users if u[6] == "active"]
    all_ent_ids = [e[0] for e in entitlements]
    exceptions: list[list[Any]] = []
    reason_choices = [
        "Согласовано с руководителем",
        "Временная замена сотрудника",
        "Проектная необходимость",
        "Требование аудита",
        "Запрос бизнеса",
    ]
    if active_user_ids:
        exc_count = min(int(profile["exception_count"]), len(active_user_ids))
        exc_users = rng.sample(active_user_ids, exc_count)
        for uid in exc_users:
            manager_id = user_by_id[uid][5]
            owner = manager_id if manager_id is not None else rng.choice(active_user_ids)
            exceptions.append([
                len(exceptions) + 1,
                uid,
                rng.choice(all_ent_ids),
                owner,
                rng.choice(reason_choices),
                rng.choice(["2027-03-31", "2027-06-30", "2027-09-30", "2027-12-31"]),
            ])

    # Сюжеты для гигиены исключений: два просроченных и одно без владельца.
    if profile["exception_issues"] and len(exceptions) >= 3:
        exceptions[0][5] = "2026-09-30"
        exceptions[1][5] = "2026-06-30"
        exceptions[2][3] = None

    # --- SoD rules ----------------------------------------------------------
    sod_rules: list[list[Any]] = []
    if int(profile["sod_per_pair"]) > 0:
        sod_rules = [
            [1, ent_id_by_code["SAP_VENDOR_CREATE"], ent_id_by_code["BANK_PAY_APPROVE"], "high"],
            [2, ent_id_by_code["AD_USER_CREATE"], ent_id_by_code["AD_PASS_RESET"], "high"],
            [3, ent_id_by_code["JIRA_ADMIN"], ent_id_by_code["JIRA_BILLING"], "medium"],
        ]

    # --- Reviews ------------------------------------------------------------
    security_users = active_by_dept.get("Безопасность") or active_user_ids
    reviewer = security_users[0] if security_users else (users[0][0] if users else None)
    reviews: list[list[Any]] = [
        [1, "2026-Q1", reviewer, "approved", "2026-04-15"],
        [2, "2026-Q2", reviewer, "approved", "2026-07-15"],
        [3, "2026-Q3", reviewer, "needs_review", "2026-10-15"],
    ]

    # --- Запись CSV ---------------------------------------------------------
    table_rows: dict[str, list[list[Any]]] = {
        "systems": systems,
        "users": users,
        "accounts": accounts,
        "entitlements": entitlements,
        "assignments": assignments,
        "usage_events": usage_events,
        "roles": roles,
        "role_assignments": role_assignments,
        "exceptions": exceptions,
        "sod_rules": sod_rules,
        "reviews": reviews,
    }

    for table, rows in table_rows.items():
        path = os.path.join(directory, CSV_FILES[table])
        columns = TABLES[table]
        with open(path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh, lineterminator="\n")
            writer.writerow(columns)
            for row in rows:
                writer.writerow(["" if value is None else value for value in row])

    outlier = None
    if outlier_uid is not None:
        outlier_user = user_by_id[outlier_uid]
        outlier = {
            "user_name": outlier_user[1],
            "department": "Бухгалтерия",
            "title": outlier_user[3],
            "rights": len(outlier_rights),
            "group_median": 12,
            "group_size": len(accounting_uids),
        }

    counts = {table: len(rows) for table, rows in table_rows.items()}
    return {
        "scenario": scenario,
        "scenario_label": profile["label"],
        "counts": counts,
        "num_users": len(users),
        "num_systems": len(systems),
        "num_entitlements": len(entitlements),
        "num_assignments": len(assignments),
        "num_roles": len(roles),
        "dead_access_rate": (dead_target / total_assignments) if total_assignments else 0.0,
        "outlier": outlier,
    }


def dataset_hash(directory: str) -> str:
    """SHA-256 от канонического дампа входных файлов (CSV, иначе JSON).

    Строки сортируются внутри файла, поэтому hash не зависит от порядка.
    Нужен, чтобы доказать детерминизм: одинаковый seed -> одинаковый hash.
    """
    digest = hashlib.sha256()
    for filename in sorted(CSV_FILES.values()):
        path = os.path.join(directory, filename)
        if os.path.exists(path):
            with open(path, encoding="utf-8-sig") as fh:
                lines = fh.read().splitlines()
            if not lines:
                continue
            header = lines[0]
            data_rows = sorted(lines[1:])
            digest.update((header + "\n").encode("utf-8"))
            for line in data_rows:
                digest.update((line + "\n").encode("utf-8"))
            continue

        # JSON-выгрузка: хэшируем канонический вид строк, чтобы не получить
        # SHA-256 пустой строки при формате входа json.
        json_path = os.path.splitext(path)[0] + ".json"
        if not os.path.exists(json_path):
            continue
        with open(json_path, encoding="utf-8-sig") as fh:
            payload = json.load(fh)
        if isinstance(payload, dict):
            payload = payload.get("rows", [])
        if not isinstance(payload, list):
            continue
        digest.update((os.path.basename(json_path) + "\n").encode("utf-8"))
        for item in sorted(
            json.dumps(row, ensure_ascii=False, sort_keys=True) for row in payload
        ):
            digest.update((item + "\n").encode("utf-8"))
    return digest.hexdigest()
