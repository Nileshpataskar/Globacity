import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'auth_scaffold.dart';
import '../../app/router.dart';
import '../../core/config/app_config.dart';
import '../../core/theme/app_spacing.dart';
import '../../core/utils/context_ext.dart';
import '../../core/widgets/widgets.dart';
import '../../data/api/api_client.dart';
import '../../data/api/token_store.dart';
import '../../data/models.dart';
import '../../data/providers.dart';
import '../profile/settings_screens.dart' show openLegalPage;
import 'auth_flow.dart';

enum _Mode { phone, email }

class LoginScreen extends ConsumerStatefulWidget {
  const LoginScreen({super.key});

  @override
  ConsumerState<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends ConsumerState<LoginScreen> {
  final _formKey = GlobalKey<FormState>();
  final _phone = TextEditingController();
  final _email = TextEditingController();
  final _password = TextEditingController();
  _Mode _mode = _Mode.phone;
  CountryOption? _country;
  bool _obscure = true;
  bool _busy = false;

  /// Resident or community admin: the same account can be both, this picks the app shown after sign-in.
  late SignInAs _as = ref.read(tokenStoreProvider).signInAs;
  bool get _admin => !AppConfig.guardApp && _as == SignInAs.management;

  @override
  void dispose() {
    _phone.dispose();
    _email.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<void> _submit(List<CountryOption> countries) async {
    if (!_formKey.currentState!.validate()) return;
    setState(() => _busy = true);
    ref.read(pendingSignupProvider.notifier).set(null); // a login is never a sign-up
    if (!AppConfig.guardApp) await ref.read(tokenStoreProvider).saveSignInAs(_as);
    if (!mounted) return;
    final session = ref.read(sessionProvider.notifier);
    if (_mode == _Mode.phone) {
      final phone = '${(_country ?? _defaultCountry(countries)).phoneCode}${_phone.text}';
      try {
        final devCode = await session.requestOtp(phone, purpose: 'login');
        if (mounted) {
          context.push('${Routes.otp}?to=${Uri.encodeComponent(phone)}${devCode != null ? '&dev=$devCode' : ''}');
        }
      } on ApiException catch (e) {
        if (!mounted) return;
        if (e.code == 'not_registered') {
          await _notRegistered(countries);
        } else {
          context.showSnack(e.message);
        }
      } catch (e) {
        if (mounted) context.showSnack(e.toString());
      } finally {
        if (mounted) setState(() => _busy = false);
      }
    } else {
      String? ticket;
      final ok = await runAction(context, () async {
        ticket = await session.loginWithPassword(_email.text.trim(), _password.text);
        return true;
      });
      if (ok == true && mounted) {
        if (ticket != null) {
          context.push(Routes.twoFactor, extra: ticket);
        } else {
          await goAfterSignIn(context, ref);
        }
      }
      if (mounted) setState(() => _busy = false);
    }
  }

  /// Unknown number on the login screen: offer sign-up (resident app) or explain (guard app). No account is created.
  Future<void> _notRegistered(List<CountryOption> countries) async {
    final country = _country ?? _defaultCountry(countries);
    final number = '${country.phoneCode} ${_phone.text}';
    final signUp = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        icon: Icon(AppConfig.guardApp ? Icons.shield_outlined : Icons.person_search_rounded, size: 36),
        title: Text(AppConfig.guardApp ? 'Not registered as staff' : 'Number not registered'),
        content: Text(AppConfig.guardApp
            ? '$number is not added as a guard yet. Ask your society admin to add you under Staff & roles, then sign in again.'
            : _admin
                ? '$number is not a community admin. Ask your platform admin to add you under Admins & access.'
                : '$number doesn\'t have a GlobaCity account yet. Create one in a minute: we\'ll verify the same number.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(AppConfig.guardApp || _admin ? 'OK' : 'Cancel')),
          if (!AppConfig.guardApp && !_admin)
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Sign up')),
        ],
      ),
    );
    if (signUp == true && mounted) {
      context.push('${Routes.signup}?phone=${Uri.encodeComponent(_phone.text)}&country=${country.iso2}');
    }
  }

  CountryOption _defaultCountry(List<CountryOption> countries) =>
      countries.firstWhere((c) => c.iso2 == 'IN', orElse: () => countries.first);

  @override
  Widget build(BuildContext context) {
    final countries = ref.watch(countriesProvider);
    return AuthScaffold(
      title: AppConfig.guardApp ? 'Guard sign in' : _admin ? 'Community admin' : 'Welcome back',
      subtitle: AppConfig.guardApp
          ? 'Use the phone number your society added you with.'
          : _admin
              ? 'Run your community: approvals, bills, notices and the gate.'
              : 'Sign in to your home: visitors, bills and your community.',
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(AppSpacing.xl, AppSpacing.sm, AppSpacing.xl, AppSpacing.xl),
          child: Form(
            key: _formKey,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                if (!AppConfig.guardApp) ...[
                  Text('Sign in as', style: context.text.labelLarge),
                  const SizedBox(height: AppSpacing.sm),
                  _SignInAsPicker(value: _as, onChanged: (v) => setState(() => _as = v)),
                  const SizedBox(height: AppSpacing.xl),
                ],
                SegmentedButton<_Mode>(
                  segments: const [
                    ButtonSegment(value: _Mode.phone, label: Text('Mobile'), icon: Icon(Icons.phone_iphone_rounded)),
                    ButtonSegment(value: _Mode.email, label: Text('Password'), icon: Icon(Icons.lock_outline_rounded)),
                  ],
                  selected: {_mode},
                  onSelectionChanged: (s) => setState(() => _mode = s.first),
                ),
                const SizedBox(height: AppSpacing.xl),
                AsyncView<List<CountryOption>>(
                  value: countries,
                  compact: true,
                  onRetry: () => ref.invalidate(countriesProvider),
                  data: (list) => _mode == _Mode.phone ? _phoneForm(list) : _passwordForm(),
                ),
                const SizedBox(height: AppSpacing.sm),
                GradientButton(
                  label: _mode == _Mode.phone ? 'Send OTP' : 'Sign in',
                  icon: Icons.arrow_forward_rounded,
                  busy: _busy,
                  onPressed: !countries.hasValue ? null : () => _submit(countries.value!),
                ),
                if (!AppConfig.guardApp && !_admin) ...[
                const SizedBox(height: AppSpacing.sm),
                Wrap(
                  alignment: WrapAlignment.center,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    Text("Don't have an account?", style: context.text.bodyMedium),
                    TextButton(onPressed: () => context.push(Routes.signup), child: const Text('Sign up')),
                  ],
                ),
                const SizedBox(height: AppSpacing.xl),
                Row(
                  children: [
                    const Expanded(child: Divider()),
                    Padding(
                      padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md),
                      child: Text('or continue with', style: context.text.bodySmall),
                    ),
                    const Expanded(child: Divider()),
                  ],
                ),
                const SizedBox(height: AppSpacing.xl),
                for (final (icon, label) in [
                  (Icons.g_mobiledata_rounded, 'Continue with Google'),
                  (Icons.apple_rounded, 'Continue with Apple'),
                ]) ...[
                  OutlinedButton.icon(
                    onPressed: () => context.showSnack('Single sign-on will be enabled once provider keys are set up.'),
                    icon: Icon(icon, size: 26),
                    label: Text(label),
                  ),
                  const SizedBox(height: AppSpacing.md),
                ],
                ],
                const SizedBox(height: AppSpacing.md),
                Wrap(
                  alignment: WrapAlignment.center,
                  children: [
                    Text('By continuing you agree to our ', style: context.text.bodySmall),
                    _Link('Terms of use', () => openLegalPage(context, terms: true)),
                    Text(' and ', style: context.text.bodySmall),
                    _Link('Privacy policy', () => openLegalPage(context, terms: false)),
                  ],
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _phoneForm(List<CountryOption> countries) {
    final country = _country ?? (countries.isEmpty ? null : _defaultCountry(countries));
    return LabeledField(
      label: 'Mobile number',
      child: TextFormField(
        controller: _phone,
        keyboardType: TextInputType.phone,
        inputFormatters: [FilteringTextInputFormatter.digitsOnly, LengthLimitingTextInputFormatter(country?.length ?? 12)],
        decoration: InputDecoration(
          hintText: '${country?.length ?? 9} digits',
          prefixIcon: country == null
              ? null
              : PopupMenuButton<CountryOption>(
                  tooltip: 'Country',
                  onSelected: (c) => setState(() => _country = c),
                  itemBuilder: (_) => [
                    for (final c in countries) PopupMenuItem(value: c, child: Text('${c.flag}  ${c.name} (${c.phoneCode})')),
                  ],
                  child: Padding(
                    padding: const EdgeInsetsDirectional.only(start: AppSpacing.lg, end: AppSpacing.sm),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text('${country.flag} ${country.phoneCode}', style: context.text.titleSmall),
                        const Icon(Icons.arrow_drop_down_rounded),
                      ],
                    ),
                  ),
                ),
          prefixIconConstraints: const BoxConstraints(minWidth: 0, minHeight: 0),
        ),
        validator: (v) =>
            (v == null || v.length != (country?.length ?? 9)) ? 'Enter ${country?.length ?? 9} digits' : null,
      ),
    );
  }

  Widget _passwordForm() {
    return Column(
      children: [
        LabeledField(
          label: 'Email or phone',
          child: TextFormField(
            controller: _email,
            keyboardType: TextInputType.emailAddress,
            decoration: const InputDecoration(hintText: 'you@example.com or +971500000002',
                prefixIcon: Icon(Icons.person_outline_rounded)),
            validator: (v) => (v == null || v.trim().length < 5) ? 'Enter your email or phone' : null,
          ),
        ),
        LabeledField(
          label: 'Password',
          child: TextFormField(
            controller: _password,
            obscureText: _obscure,
            decoration: InputDecoration(
              hintText: '••••••••',
              prefixIcon: const Icon(Icons.lock_outline_rounded),
              suffixIcon: IconButton(
                icon: Icon(_obscure ? Icons.visibility_off_outlined : Icons.visibility_outlined),
                onPressed: () => setState(() => _obscure = !_obscure),
              ),
            ),
            validator: (v) => (v == null || v.isEmpty) ? 'Enter your password' : null,
          ),
        ),
        Align(
          alignment: AlignmentDirectional.centerEnd,
          child: TextButton(onPressed: () => context.push(Routes.forgotPassword), child: const Text('Forgot password?')),
        ),
      ],
    );
  }
}

/// Two large cards: Resident / Community admin.
class _SignInAsPicker extends StatelessWidget {
  const _SignInAsPicker({required this.value, required this.onChanged});

  final SignInAs value;
  final ValueChanged<SignInAs> onChanged;

  @override
  Widget build(BuildContext context) {
    Widget card(SignInAs v, IconData icon, String title, String sub) {
      final on = value == v;
      final scheme = context.scheme;
      return Expanded(
        child: Semantics(
          button: true,
          selected: on,
          child: InkWell(
            borderRadius: BorderRadius.circular(16),
            onTap: () => onChanged(v),
            child: AnimatedContainer(
              duration: const Duration(milliseconds: 180),
              padding: const EdgeInsets.all(AppSpacing.md),
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(16),
                color: on ? scheme.primaryContainer.withValues(alpha: .55) : scheme.surface,
                border: Border.all(color: on ? scheme.primary : scheme.outlineVariant, width: on ? 2 : 1),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Icon(icon, color: on ? scheme.primary : scheme.onSurfaceVariant),
                      const Spacer(),
                      Icon(on ? Icons.radio_button_checked_rounded : Icons.radio_button_off_rounded, size: 20,
                          color: on ? scheme.primary : scheme.outline),
                    ],
                  ),
                  const SizedBox(height: AppSpacing.sm),
                  Text(title, style: context.text.titleSmall?.copyWith(fontWeight: FontWeight.w700)),
                  const SizedBox(height: 2),
                  Text(sub, style: context.text.bodySmall?.copyWith(color: scheme.onSurfaceVariant)),
                ],
              ),
            ),
          ),
        ),
      );
    }

    return Row(
      children: [
        card(SignInAs.resident, Icons.home_rounded, 'Resident', 'My flat, visitors, bills'),
        const SizedBox(width: AppSpacing.md),
        card(SignInAs.management, Icons.admin_panel_settings_rounded, 'Community admin', 'Manage the community'),
      ],
    );
  }
}

class _Link extends StatelessWidget {
  const _Link(this.label, this.onTap);

  final String label;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => GestureDetector(
        onTap: onTap,
        child: Text(label, style: context.text.bodySmall?.copyWith(color: context.scheme.primary, fontWeight: FontWeight.w600)),
      );
}
