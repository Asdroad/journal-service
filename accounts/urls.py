from django.urls import path

from . import views

urlpatterns = [
    path("register", views.register, name="register"),
    path("login", views.login, name="login"),
    path("logout", views.logout, name="logout"),
    path("account", views.account, name="account"),
    path("admin/users", views.admin_users, name="admin_users"),
    path("admin/users/<int:user_id>/role", views.admin_set_role, name="admin_set_role"),
    path("admin/users/<int:user_id>/delete", views.admin_delete, name="admin_delete"),
]
