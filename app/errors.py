"""Пользовательские исключения приложения для разделения ошибок базы, целостности и правил."""


class AppError(Exception):
    """Базовое исключение приложения."""


class DatabaseError(AppError):
    """Ошибка подключения к SQLite или выполнения SQL-операции."""


class DataIntegrityError(DatabaseError):
    """Противоречие между статусом заказа и таблицами refunds/certificates."""


class OrderNotFoundError(AppError):
    """Заказ не найден среди заказов указанного покупателя."""


class BusinessRuleError(AppError):
    """Запрошенная операция запрещена бизнес-правилами магазина."""


class LLMError(AppError):
    """Ошибка взаимодействия с языковой моделью или некорректный формат её ответа."""


class ToolExecutionError(AppError):
    """Ошибка валидации аргументов или запрещённый вызов инструмента."""


class SessionActionError(AppError):
    """Ошибка обработки сессии или подтверждения действия."""

