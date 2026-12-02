import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/theme/app_spacing.dart';
import '../../core/utils/context_ext.dart';
import '../../core/utils/formatters.dart';
import '../../core/widgets/widgets.dart';
import '../../data/actions.dart';
import '../../data/models.dart';
import '../../data/providers.dart';
import '../manage/manage_kit.dart' show confirmDialog;

/// People on the flats I own or rent: approve or decline family requests, remove family members.
class MyHouseholdScreen extends ConsumerWidget {
  const MyHouseholdScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final isPrimary = ref.watch(propertiesProvider).value?.any((p) => p.isApproved && p.isPrimary);
    return Scaffold(
      appBar: AppBar(title: const Text('People in my flat')),
      body: RefreshIndicator(
        onRefresh: () => ref.refresh(myHouseholdProvider.future),
        child: AsyncView<List<HouseholdMember>>(
          value: ref.watch(myHouseholdProvider),
          onRetry: () => ref.invalidate(myHouseholdProvider),
          data: (people) {
            if (people.isEmpty) {
              return ListView(children: [
                isPrimary == false
                    ? const EmptyState(
                        icon: Icons.family_restroom_rounded,
                        title: 'For owners and tenants',
                        message: 'The owner or tenant of a flat sees who lives there and approves family requests.')
                    : const EmptyState(
                        icon: Icons.family_restroom_rounded,
                        title: 'No one else on your flat yet',
                        message: 'When family members ask to join your flat, you can approve them here.'),
              ]);
            }
            final pending = people.where((p) => p.isPending).toList();
            final current = people.where((p) => !p.isPending).toList();
            return ListView(
              padding: const EdgeInsets.fromLTRB(AppSpacing.lg, 0, AppSpacing.lg, AppSpacing.xxl),
              children: [
                if (pending.isNotEmpty) ...[
                  const SectionHeader(title: 'Waiting for approval'),
                  for (final p in pending) ...[_RequestCard(member: p), const SizedBox(height: AppSpacing.md)],
                ],
                if (current.isNotEmpty) ...[
                  const SectionHeader(title: 'On your flat'),
                  for (final p in current) ...[_MemberCard(member: p), const SizedBox(height: AppSpacing.md)],
                ],
              ],
            );
          },
        ),
      ),
    );
  }
}

class _PersonRow extends StatelessWidget {
  const _PersonRow({required this.member, required this.subtitle, this.trailing});

  final HouseholdMember member;
  final String subtitle;
  final Widget? trailing;

  @override
  Widget build(BuildContext context) => Row(
        children: [
          AppAvatar(name: member.name, imageUrl: member.avatarUrl),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(member.name, style: context.text.titleSmall),
                const SizedBox(height: 2),
                Text(subtitle, style: context.text.bodySmall),
              ],
            ),
          ),
          ?trailing,
        ],
      );
}

/// A pending request: family requests are mine to approve; owner / tenant requests go to the office.
class _RequestCard extends ConsumerStatefulWidget {
  const _RequestCard({required this.member});

  final HouseholdMember member;

  @override
  ConsumerState<_RequestCard> createState() => _RequestCardState();
}

class _RequestCardState extends ConsumerState<_RequestCard> {
  String? _busy;

  Future<void> _act(String action) async {
    final m = widget.member;
    if (action == 'reject' &&
        !await confirmDialog(context, 'Decline ${m.name}\'s request to join ${m.unitLabel}?', action: 'Decline', danger: true)) {
      return;
    }
    if (!mounted) return;
    // Keep the messenger: this card goes away once the list refreshes.
    final messenger = ScaffoldMessenger.of(context);
    setState(() => _busy = action);
    try {
      await ref.read(actionsProvider).householdAction(m.id, action);
      messenger.showSnackBar(SnackBar(
          content: Text(action == 'approve' ? '${m.name} can now use the app for ${m.unitLabel}' : 'Request declined')));
    } catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.toString())));
    } finally {
      if (mounted) setState(() => _busy = null);
    }
  }

  @override
  Widget build(BuildContext context) {
    final m = widget.member;
    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _PersonRow(
            member: m,
            subtitle: '${m.unitLabel} · asked ${Fmt.relative(m.createdAt)}',
            trailing: StatusChip(label: m.role.label, tone: Tone.warning),
          ),
          if (m.note.isNotEmpty) ...[
            const SizedBox(height: AppSpacing.sm),
            Text('"${m.note}"', style: context.text.bodySmall?.copyWith(fontStyle: FontStyle.italic)),
          ],
          const SizedBox(height: AppSpacing.md),
          if (m.isFamily)
            Row(
              children: [
                Expanded(
                  child: OutlinedButton(
                    style: OutlinedButton.styleFrom(foregroundColor: context.palette.danger),
                    onPressed: _busy == null ? () => _act('reject') : null,
                    child: Text(_busy == 'reject' ? 'Declining...' : 'Decline'),
                  ),
                ),
                const SizedBox(width: AppSpacing.md),
                Expanded(
                  child: FilledButton(
                    onPressed: _busy == null ? () => _act('approve') : null,
                    child: Text(_busy == 'approve' ? 'Approving...' : 'Approve'),
                  ),
                ),
              ],
            )
          else
            Row(children: [
              Icon(Icons.info_outline_rounded, size: 16, color: context.palette.info),
              const SizedBox(width: AppSpacing.sm),
              Expanded(
                child: Text('The community office reviews owner and tenant requests. '
                    'Contact them if you did not expect this.', style: context.text.bodySmall),
              ),
            ]),
        ],
      ),
    );
  }
}

class _MemberCard extends ConsumerWidget {
  const _MemberCard({required this.member});

  final HouseholdMember member;

  Future<void> _remove(BuildContext context, WidgetRef ref) async {
    final m = member;
    final ok = await confirmDialog(
      context,
      'Remove ${m.name} from ${m.unitLabel}? They will be moved out and lose access to this flat in the app. '
      'Their past records are kept.',
      action: 'Remove',
      danger: true,
    );
    if (!ok || !context.mounted) return;
    final messenger = ScaffoldMessenger.of(context);
    try {
      await ref.read(actionsProvider).householdAction(m.id, 'remove');
      messenger.showSnackBar(SnackBar(content: Text('${m.name} removed from ${m.unitLabel}')));
    } catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.toString())));
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final m = member;
    final details = [
      m.unitLabel,
      if (m.phone.isNotEmpty) m.phone,
      if (!m.isResident) 'Lives elsewhere',
      if (m.movedInAt != null) 'Since ${Fmt.date(m.movedInAt!)}',
    ].join(' · ');
    return AppCard(
      child: _PersonRow(
        member: m,
        subtitle: details,
        trailing: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            StatusChip(label: m.role.label, tone: m.isFamily ? Tone.neutral : Tone.primary),
            if (m.isFamily)
              PopupMenuButton<String>(
                tooltip: 'More',
                onSelected: (_) => _remove(context, ref),
                itemBuilder: (_) => const [PopupMenuItem(value: 'remove', child: Text('Remove'))],
              ),
          ],
        ),
      ),
    );
  }
}
