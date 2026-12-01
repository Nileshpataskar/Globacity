import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'auth_scaffold.dart';
import 'code_input.dart';
import '../../app/router.dart';
import '../../core/config/app_config.dart';
import '../../core/theme/app_spacing.dart';
import '../../core/utils/context_ext.dart';
import '../../core/widgets/widgets.dart';
import '../../data/api/api_client.dart';
import '../../data/providers.dart';
import 'auth_flow.dart';

/// Second sign-in step for accounts with two-factor authentication: the 6-digit code from the authenticator app.
class TwoFactorScreen extends ConsumerStatefulWidget {
  const TwoFactorScreen({super.key, required this.ticket});

  /// Short-lived (5 minutes) ticket from the first step (SMS code or password).
  final String ticket;

  @override
  ConsumerState<TwoFactorScreen> createState() => _TwoFactorScreenState();
}

class _TwoFactorScreenState extends ConsumerState<TwoFactorScreen> {
  final _controller = TextEditingController();
  final _focus = FocusNode();
  bool _verifying = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _controller.addListener(() {
      if (_error != null && _controller.text.isNotEmpty) _error = null;
      setState(() {});
    });
  }

  @override
  void dispose() {
    _controller.dispose();
    _focus.dispose();
    super.dispose();
  }

  Future<void> _verify() async {
    if (_verifying || _controller.text.length != 6) return;
    setState(() {
      _verifying = true;
      _error = null;
    });
    try {
      await ref.read(sessionProvider.notifier).verifyTwoFactor(widget.ticket, _controller.text);
    } on ApiException catch (e) {
      if (!mounted) return;
      if (e.fields.containsKey('ticket')) {
        // Took longer than 5 minutes: start again from the phone / password step.
        context.go(Routes.login);
        context.showSnack(e.fields['ticket']!);
        return;
      }
      _controller.clear();
      setState(() {
        _verifying = false;
        _error = e.fields['code'] ?? e.message;
      });
      _focus.requestFocus();
      return;
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _verifying = false;
        _error = e.toString();
      });
      return;
    }
    if (!mounted) return;
    try {
      await goAfterSignIn(context, ref);
    } catch (e) {
      if (mounted) {
        context.showSnack(e.toString());
        setState(() => _verifying = false);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return AuthScaffold(
      title: 'Two-step sign-in',
      subtitle: 'Your account has two-step sign-in. Enter the 6-digit code from your authenticator app.',
      icon: Icons.verified_user_rounded,
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.symmetric(horizontal: AppSpacing.xl),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const SizedBox(height: AppSpacing.xxl),
              CodeInput(controller: _controller, focusNode: _focus, hasError: _error != null, onSubmitted: (_) => _verify()),
              const SizedBox(height: AppSpacing.md),
              AnimatedSwitcher(
                duration: const Duration(milliseconds: 200),
                child: _error == null
                    ? Text('The code changes every 30 seconds.', key: const ValueKey('hint'),
                        style: context.text.bodySmall, textAlign: TextAlign.center)
                    : Row(
                        key: ValueKey(_error),
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          Icon(Icons.error_outline_rounded, size: 16, color: context.palette.danger),
                          const SizedBox(width: AppSpacing.xs),
                          Flexible(
                            child: Text(_error!, style: context.text.bodySmall?.copyWith(color: context.palette.danger)),
                          ),
                        ],
                      ),
              ),
              const SizedBox(height: AppSpacing.xl),
              GradientButton(
                label: 'Verify & continue',
                icon: Icons.check_rounded,
                busy: _verifying,
                onPressed: _controller.text.length == 6 ? _verify : null,
              ),
              const SizedBox(height: AppSpacing.md),
              TextButton(
                onPressed: _verifying ? null : () => context.go(Routes.login),
                child: const Text('Start again'),
              ),
              const SizedBox(height: AppSpacing.sm),
              Text(
                'Lost your phone? Contact ${AppConfig.supportEmail} to get back into your account.',
                style: context.text.bodySmall,
                textAlign: TextAlign.center,
              ),
            ],
          ),
        ),
      ),
    );
  }
}
