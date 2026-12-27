from django.contrib.auth import views as auth
from django.http import HttpResponse
from django.urls import path

from rescue.views import api, chat, console

urlpatterns = [
    path("favicon.ico", lambda request: HttpResponse(status=204)),
    path("", chat.home, name="home"),
    path("demo/start/", chat.demo_start, name="demo-start"),
    path("chat/<uuid:conversation_id>/", chat.chat, name="chat"),
    path("chat/<uuid:conversation_id>/messages/", chat.chat_messages, name="chat-messages"),
    path("chat/<uuid:conversation_id>/skip-time/", chat.demo_skip_time, name="demo-skip-time"),
    path("call/<uuid:conversation_id>/", chat.call, name="call"),
    path("call/<uuid:conversation_id>/turn/", chat.call_turn, name="call-turn"),
    path("login/", auth.LoginView.as_view(template_name="rescue/login.html"), name="login"),
    path("logout/", auth.LogoutView.as_view(), name="logout"),
    path("console/", console.conversation_list, name="console"),
    path("console/c/<uuid:conversation_id>/", console.conversation_detail, name="conversation"),
    path("console/c/<uuid:conversation_id>/act/", console.conversation_action, name="conversation-action"),
    path("console/metrics/", console.metrics_page, name="metrics"),
    path("console/brands/", console.brands, name="brands"),
    path("console/llm/", console.llm_audit, name="llm-audit"),
    # Test hooks. Paths are fixed by the brief and have no trailing slash.
    path("api/eval/conversations", api.eval_start, name="eval-start"),
    path("api/eval/conversations/<str:conversation_id>/messages", api.eval_message, name="eval-message"),
    path("api/tms/webhook/<str:token>/", api.tms_webhook, name="tms-webhook"),
    path("ping", api.ping, name="ping"),
    path("healthz", api.health, name="health"),
]
