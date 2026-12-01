import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:share_plus/share_plus.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../app/router.dart';
import '../../core/config/app_config.dart';
import '../../core/config/env.dart';
import '../../core/theme/app_spacing.dart';
import '../../core/utils/context_ext.dart';
import '../../core/utils/formatters.dart';
import '../../core/widgets/widgets.dart';
import '../../data/actions.dart';
import '../../data/models.dart';
import '../../data/providers.dart';

const _labels = {
  'visitor_at_gate': 'Visitor at gate',
  'daily_help_entry': 'Daily help entry / exit',
  'deliveries': 'Deliveries',
  'notices': 'Notices & broadcasts',
  'payment_reminders': 'Payment reminders',
  'polls_events': 'Polls & events',
  'forum_replies': 'Forum replies',
  'helpdesk_updates': 'Help desk updates',
  'show_in_directory': 'Show me in the resident directory',
  'show_phone': 'Show my phone number',
  'show_unit': 'Show my unit number',
  'allow_messages': 'Allow residents to message me',
  'allow_guard_calls': 'Allow guard to call me',
};

/// Server-backed toggles (saved to /me/settings/).
class _ToggleList extends ConsumerWidget {
  const _ToggleList({required this.title, required this.group, required this.intro});

  final String title;
  final String group;
  final String intro;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Scaffold(
      appBar: AppBar(title: Text(title)),
      body: AsyncView<Map<String, Map<String, bool>>>(
        value: ref.watch(userSettingsProvider),
        onRetry: () => ref.invalidate(userSettingsProvider),
        data: (all) {
          final prefs = all[group] ?? {};
          return ListView(
            padding: AppSpacing.screenAll,
            children: [
              Text(intro, style: context.text.bodySmall),
              const SizedBox(height: AppSpacing.md),
              AppCard(
                padding: EdgeInsets.zero,
                child: Column(
                  children: [
                    for (final (i, e) in prefs.entries.indexed) ...[
                      if (i > 0) const Divider(indent: AppSpacing.lg, endIndent: AppSpacing.lg),
                      SwitchListTile(
                        value: e.value,
                        onChanged: (_) => ref.read(userSettingsProvider.notifier).toggle(group, e.key),
                        title: Text(_labels[e.key] ?? e.key),
                      ),
                    ],
                  ],
                ),
              ),
            ],
          );
        },
      ),
    );
  }
}

class NotificationSettingsScreen extends StatelessWidget {
  const NotificationSettingsScreen({super.key});

  @override
  Widget build(BuildContext context) => const _ToggleList(
        title: 'Notification settings',
        group: 'notification_prefs',
        intro: 'Choose which notifications you receive. Entry requests at the gate are always delivered.',
      );
}

/// Opens the full Terms of use or Privacy policy published by the server; falls back to the in-app summary.
Future<void> openLegalPage(BuildContext context, {required bool terms}) async {
  final uri = Uri.parse('${Env.apiBase}/legal/${terms ? 'terms' : 'privacy'}/');
  try {
    if (await launchUrl(uri, mode: LaunchMode.inAppBrowserView)) return;
  } catch (_) {}
  if (context.mounted) context.push(terms ? Routes.terms : Routes.privacyPolicy);
}

const _privacyHelp = {
  'show_in_directory': 'Optional and off unless you turn it on. Lets neighbours find you in the resident directory.',
  'show_phone': 'Lets residents who can see you in the directory call you.',
  'show_unit': 'Shows your flat number next to your name.',
  'allow_messages': 'Residents can start a chat with you in the app.',
  'allow_guard_calls': 'Security can call you about visitors and deliveries.',
};

/// Profile > Privacy & security: what others see, signed-in devices, your data, legal pages.
class PrivacySettingsScreen extends ConsumerWidget {
  const PrivacySettingsScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final user = ref.watch(userProvider);
    final sessions = ref.watch(deviceSessionsProvider);
    return Scaffold(
      appBar: AppBar(title: const Text('Privacy & security')),
      body: RefreshIndicator(
        onRefresh: () async {
          ref.invalidate(userSettingsProvider);
          ref.invalidate(deviceSessionsProvider);
          await ref.read(deviceSessionsProvider.future).catchError((_) => <DeviceSession>[]);
        },
        child: ListView(
          padding: const EdgeInsets.fromLTRB(AppSpacing.lg, 0, AppSpacing.lg, AppSpacing.xxl),
          children: [
            Text('You decide what other people in your community can see. All of these are optional and you can '
                'change them any time.', style: context.text.bodySmall),
            TileGroup(
              title: 'What others can see',
              children: [
                AsyncView<Map<String, Map<String, bool>>>(
                  value: ref.watch(userSettingsProvider),
                  compact: true,
                  skeleton: const Padding(padding: EdgeInsets.all(AppSpacing.lg), child: SkeletonLines(lines: 4)),
                  onRetry: () => ref.invalidate(userSettingsProvider),
                  data: (all) {
                    final prefs = all['privacy_prefs'] ?? {};
                    return Column(
                      children: [
                        for (final (i, e) in prefs.entries.indexed) ...[
                          if (i > 0) const Divider(indent: AppSpacing.lg, endIndent: AppSpacing.lg),
                          SwitchListTile(
                            value: e.value,
                            onChanged: (_) => ref.read(userSettingsProvider.notifier).toggle('privacy_prefs', e.key),
                            title: Text(_labels[e.key] ?? e.key),
                            subtitle: _privacyHelp[e.key] == null ? null : Text(_privacyHelp[e.key]!),
                          ),
                        ],
                      ],
                    );
                  },
                ),
              ],
            ),
            TileGroup(
              title: 'Sign-in',
              children: [
                MenuTile(
                  icon: Icons.devices_rounded,
                  title: 'Signed-in devices',
                  subtitle: switch (sessions) {
                    AsyncData(:final value) =>
                      '${value.length} device${value.length == 1 ? '' : 's'} · sign out the ones you don\'t use',
                    _ => 'See where you are signed in',
                  },
                  onTap: () => context.push(Routes.signedInDevices),
                ),
                MenuTile(
                  icon: Icons.verified_user_outlined,
                  title: 'Two-step sign-in',
                  subtitle: user.twoFactorEnabled
                      ? 'On · you enter a code from your authenticator app when signing in'
                      : user.twoFactorSetupRequired
                          ? 'Required for your admin account · turn it on in the admin dashboard under Security'
                          : 'Off',
                  trailing: StatusChip(label: user.twoFactorEnabled ? 'On' : 'Off',
                      tone: user.twoFactorEnabled ? Tone.success : (user.twoFactorSetupRequired ? Tone.warning : Tone.neutral)),
                ),
              ],
            ),
            TileGroup(
              title: 'Your data',
              children: [
                MenuTile(
                  icon: Icons.download_rounded,
                  title: 'Download my data',
                  subtitle: 'A copy of everything we hold about you',
                  onTap: () => _downloadData(context, ref),
                ),
                MenuTile(
                  icon: Icons.person_remove_outlined,
                  title: 'Delete my account',
                  subtitle: 'Close your account and remove your personal details',
                  color: context.palette.danger,
                  onTap: () => _deleteAccount(context, ref),
                ),
              ],
            ),
            TileGroup(
              title: 'Legal',
              children: [
                MenuTile(icon: Icons.privacy_tip_outlined, title: 'Privacy policy',
                    onTap: () => openLegalPage(context, terms: false)),
                MenuTile(icon: Icons.description_outlined, title: 'Terms of use',
                    onTap: () => openLegalPage(context, terms: true)),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _downloadData(BuildContext context, WidgetRef ref) async {
    final go = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        icon: const Icon(Icons.download_rounded, size: 36),
        title: const Text('Download my data'),
        content: const Text('You\'ll get one file (my-globacity-data.json) with your profile and settings, the homes you '
            'belong to, your household (family, vehicles, pets), visitors you invited, bills and payments, help desk '
            'requests, poll votes, event replies, forum posts and listings, signed-in devices, recent notifications '
            'and the consents you gave.\n\nIt contains personal information, so keep it somewhere safe.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Download')),
        ],
      ),
    );
    if (go != true || !context.mounted) return;
    context.showSnack('Preparing your data...');
    final json = await runAction(context, () => ref.read(actionsProvider).exportMyData());
    if (json == null || !context.mounted) return;
    try {
      await SharePlus.instance.share(ShareParams(
        files: [XFile.fromData(utf8.encode(json), mimeType: 'application/json', name: 'my-globacity-data.json')],
        fileNameOverrides: const ['my-globacity-data.json'],
        subject: 'My ${AppConfig.appName} data',
      ));
    } catch (_) {
      if (context.mounted) context.showSnack('Saving files is not available on this device');
    }
  }

  Future<void> _deleteAccount(BuildContext context, WidgetRef ref) async {
    final confirmed = await showDialog<bool>(context: context, builder: (_) => const _DeleteAccountDialog());
    if (confirmed != true || !context.mounted) return;
    final message = await runAction(context, () => ref.read(actionsProvider).deleteAccount());
    if (message == null || !context.mounted) return;
    context.go(Routes.login);
    context.showSnack(message);
  }
}

class _DeleteAccountDialog extends StatefulWidget {
  const _DeleteAccountDialog();

  @override
  State<_DeleteAccountDialog> createState() => _DeleteAccountDialogState();
}

class _DeleteAccountDialogState extends State<_DeleteAccountDialog> {
  final _confirm = TextEditingController();

  @override
  void dispose() {
    _confirm.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ok = _confirm.text.trim().toUpperCase() == 'DELETE';
    Widget point(IconData icon, String text) => Padding(
          padding: const EdgeInsets.only(bottom: AppSpacing.sm),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Icon(icon, size: 18, color: context.palette.textMuted),
              const SizedBox(width: AppSpacing.sm),
              Expanded(child: Text(text, style: context.text.bodyMedium)),
            ],
          ),
        );
    return AlertDialog(
      icon: Icon(Icons.warning_amber_rounded, size: 36, color: context.palette.danger),
      title: const Text('Delete your account?'),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            point(Icons.person_off_outlined, 'Your name, phone number, email and photo are removed, and you leave the homes you belong to.'),
            point(Icons.lock_outline_rounded, 'Your account is closed and you\'ll be signed out on all devices.'),
            point(Icons.receipt_long_outlined,
                'Bills and payments for your flat are kept without your name, because the law requires us to keep financial records.'),
            point(Icons.undo_rounded, 'This can\'t be undone. To use the app again you\'ll need to sign up and join your community again.'),
            const SizedBox(height: AppSpacing.sm),
            Text('Type DELETE to confirm', style: context.text.labelLarge),
            const SizedBox(height: AppSpacing.xs),
            TextField(
              controller: _confirm,
              autofocus: true,
              textCapitalization: TextCapitalization.characters,
              decoration: const InputDecoration(hintText: 'DELETE'),
              onChanged: (_) => setState(() {}),
            ),
          ],
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Cancel')),
        FilledButton(
          style: FilledButton.styleFrom(backgroundColor: context.palette.danger),
          onPressed: ok ? () => Navigator.pop(context, true) : null,
          child: const Text('Delete account'),
        ),
      ],
    );
  }
}

/// Devices signed in to this account; sign out the ones you don't recognise.
class SignedInDevicesScreen extends ConsumerWidget {
  const SignedInDevicesScreen({super.key});

  Future<bool> _confirm(BuildContext context, String title, String message, String action) async =>
      await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: Text(title),
          content: Text(message),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: Text(action)),
          ],
        ),
      ) ==
      true;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final actions = ref.read(actionsProvider);
    return Scaffold(
      appBar: AppBar(title: const Text('Signed-in devices')),
      body: RefreshIndicator(
        onRefresh: () => ref.refresh(deviceSessionsProvider.future),
        child: AsyncView<List<DeviceSession>>(
          value: ref.watch(deviceSessionsProvider),
          onRetry: () => ref.invalidate(deviceSessionsProvider),
          data: (list) {
            final others = list.where((d) => !d.isCurrent).length;
            return ListView(
              padding: AppSpacing.screenAll,
              children: [
                Text('If you see a device you don\'t recognise, sign it out. It will need to sign in again.',
                    style: context.text.bodySmall),
                const SizedBox(height: AppSpacing.md),
                if (list.isEmpty)
                  const EmptyState(icon: Icons.devices_rounded, title: 'No devices found')
                else
                  for (final d in list) ...[
                    AppCard(
                      borderColor: d.isCurrent ? context.scheme.primary.withValues(alpha: 0.4) : null,
                      child: Row(
                        children: [
                          IconBadge(icon: _icon(d.device), color: d.isCurrent ? context.scheme.primary : null),
                          const SizedBox(width: AppSpacing.md),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(d.device, style: context.text.titleSmall),
                                const SizedBox(height: 2),
                                Text(
                                  [
                                    d.isCurrent ? 'Active now' : 'Last active ${Fmt.relative(d.lastSeenAt)}',
                                    'Signed in ${Fmt.date(d.createdAt)}',
                                    if (d.ipAddress.isNotEmpty) d.ipAddress,
                                  ].join(' · '),
                                  style: context.text.bodySmall,
                                ),
                                if (d.isCurrent || d.twoFactor) ...[
                                  const SizedBox(height: AppSpacing.xs),
                                  Wrap(spacing: AppSpacing.xs, runSpacing: AppSpacing.xs, children: [
                                    if (d.isCurrent) const StatusChip(label: 'This device', tone: Tone.primary),
                                    if (d.twoFactor)
                                      const StatusChip(label: 'Two-step', tone: Tone.success, icon: Icons.verified_user_outlined),
                                  ]),
                                ],
                              ],
                            ),
                          ),
                          if (!d.isCurrent)
                            TextButton(
                              style: TextButton.styleFrom(foregroundColor: context.palette.danger),
                              onPressed: () async {
                                if (!await _confirm(context, 'Sign out this device?',
                                    '${d.device} will be signed out and will need to sign in again.', 'Sign out')) {
                                  return;
                                }
                                if (context.mounted) {
                                  await runAction(context, () => actions.signOutDevice(d.id), success: 'Device signed out');
                                }
                              },
                              child: const Text('Sign out'),
                            ),
                        ],
                      ),
                    ),
                    const SizedBox(height: AppSpacing.md),
                  ],
                if (others > 0) ...[
                  const SizedBox(height: AppSpacing.sm),
                  OutlinedButton.icon(
                    style: OutlinedButton.styleFrom(foregroundColor: context.palette.danger),
                    onPressed: () async {
                      if (!await _confirm(context, 'Sign out all other devices?',
                          'Every device except this one will be signed out and will need to sign in again.', 'Sign out all')) {
                        return;
                      }
                      if (!context.mounted) return;
                      final msg = await runAction(context, actions.signOutOtherDevices);
                      if (msg != null && context.mounted) context.showSnack(msg);
                    },
                    icon: const Icon(Icons.logout_rounded),
                    label: const Text('Sign out all other devices'),
                  ),
                ],
              ],
            );
          },
        ),
      ),
    );
  }

  static IconData _icon(String device) {
    final d = device.toLowerCase();
    if (d.contains('guard')) return Icons.shield_outlined;
    if (d.contains('android') || d.contains('iphone') || d.contains('ios')) return Icons.smartphone_rounded;
    if (d.contains('web') || d.contains('mozilla') || d.contains('chrome') || d.contains('safari')) return Icons.language_rounded;
    return Icons.devices_other_rounded;
  }
}

class LegalScreen extends StatelessWidget {
  const LegalScreen({super.key, required this.isTerms});

  final bool isTerms;

  @override
  Widget build(BuildContext context) {
    final sections = isTerms
        ? [
            ('1. Acceptance', 'By using ${AppConfig.appName} you agree to these terms and to the rules of your community association.'),
            ('2. Accounts', 'You are responsible for keeping your login and OTP codes confidential and for all activity on your account.'),
            ('3. Visitor management', 'Approvals you give through the app are treated as your authorisation for entry into the community.'),
            ('4. Payments', 'Payments are processed by licensed payment partners in your country. Receipts are issued electronically.'),
            ('5. Community conduct', 'Content posted in forums, classifieds and chats must be respectful and lawful. Management may remove content.'),
            ('6. Changes', 'We may update these terms. Continued use after changes means you accept the revised terms.'),
          ]
        : const [
            ('Data we collect', 'Name, contact details, unit information, visitor logs and payment history needed to operate community services.'),
            ('How we use it', 'To manage gate access, process payments, send notifications and provide support.'),
            ('Sharing', 'Data is shared with your community management and security staff only as needed. We never sell personal data.'),
            ('Retention', 'Visitor logs are retained for 12 months unless local law requires otherwise.'),
            ('Your rights', 'You can request access, correction or deletion of your data by contacting ${AppConfig.supportEmail}.'),
          ];
    return Scaffold(
      appBar: AppBar(title: Text(isTerms ? 'Terms of use' : 'Privacy policy')),
      body: ListView(
        padding: AppSpacing.screenAll,
        children: [
          Text('Last updated: 1 October 2026', style: context.text.bodySmall),
          for (final (title, body) in sections) ...[
            const SizedBox(height: AppSpacing.xl),
            Text(title, style: context.text.titleMedium),
            const SizedBox(height: AppSpacing.sm),
            Text(body, style: context.text.bodyMedium),
          ],
          const SizedBox(height: AppSpacing.xxl),
        ],
      ),
    );
  }
}
