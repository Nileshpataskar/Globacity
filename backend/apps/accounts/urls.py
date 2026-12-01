from django.urls import path
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework_simplejwt.views import TokenRefreshView  # uses SIMPLE_JWT TOKEN_REFRESH_SERIALIZER

from . import views

RefreshView = extend_schema_view(post=extend_schema(tags=['Auth']))(TokenRefreshView)

urlpatterns = [
    path('auth/otp/request/', views.OTPRequestView.as_view(), name='otp-request'),
    path('auth/otp/verify/', views.OTPVerifyView.as_view(), name='otp-verify'),
    path('auth/login/', views.PasswordLoginView.as_view(), name='password-login'),
    path('auth/token/refresh/', RefreshView.as_view(), name='token-refresh'),
    path('auth/logout/', views.LogoutView.as_view(), name='logout'),
    path('auth/password/forgot/', views.ForgotPasswordView.as_view(), name='password-forgot'),
    path('auth/password/reset/', views.ResetPasswordView.as_view(), name='password-reset'),
    path('me/', views.MeView.as_view(), name='me'),
    path('me/settings/', views.MeSettingsView.as_view(), name='me-settings'),
    path('me/password/', views.ChangePasswordView.as_view(), name='me-password'),
    # Two-factor authentication
    path('auth/2fa/verify/', views.TwoFactorVerifyView.as_view(), name='2fa-verify'),
    path('me/2fa/setup/', views.TwoFactorSetupView.as_view(), name='2fa-setup'),
    path('me/2fa/enable/', views.TwoFactorEnableView.as_view(), name='2fa-enable'),
    path('me/2fa/disable/', views.TwoFactorDisableView.as_view(), name='2fa-disable'),
    # Signed-in devices
    path('me/sessions/', views.SessionListView.as_view(), name='sessions'),
    path('me/sessions/sign-out-others/', views.SignOutOthersView.as_view(), name='sessions-sign-out-others'),
    path('me/sessions/<uuid:pk>/', views.SessionDetailView.as_view(), name='session-detail'),
    # Privacy (PDPL)
    path('me/consents/', views.ConsentView.as_view(), name='consents'),
    path('me/export/', views.DataExportView.as_view(), name='data-export'),
    path('me/delete/', views.DeleteAccountView.as_view(), name='delete-account'),
    path('legal/', views.LegalView.as_view(), name='legal'),
]
