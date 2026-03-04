class HassAssistantError(Exception):
    pass


class HomeAssistantRequestError(HassAssistantError):
    pass


class HomeAssistantAuthError(HomeAssistantRequestError):
    pass


class HomeAssistantResponseError(HomeAssistantRequestError):
    pass


class XiaoAiBridgeError(HassAssistantError):
    pass

