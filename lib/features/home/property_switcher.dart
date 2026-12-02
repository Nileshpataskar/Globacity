import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../app/router.dart';
import '../../core/theme/app_spacing.dart';
import '../../core/utils/context_ext.dart';
import '../../core/utils/formatters.dart';
import '../../core/widgets/widgets.dart';
import '../../data/actions.dart';
import '../../data/models.dart';
import '../../data/providers.dart';

/// Lists the user's units; selecting one re-renders the whole app for that unit (and its country).
/// Each flat can also be left (move out) or its pending request cancelled.
Future<void> showPropertySwitcher(BuildContext context) =>
    showAppSheet(context, title: 'My properties', child: const _PropertyList());

class _PropertyList extends ConsumerWidget {
  const _PropertyList();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final current = ref.watch(currentPropertyProvider).value;
    return AsyncView<List<Property>>(
      value: ref.watch(propertiesProvider),
      compact: true,
      onRetry: () => ref.invalidate(propertiesProvider),
      data: (properties) => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          for (final p in properties) ...[
            _PropertyCard(property: p, selected: p.id == current?.id),
            const SizedBox(height: AppSpacing.md),
          ],
          OutlinedButton.icon(
            onPressed: () {
              Navigator.pop(context);
              context.push(Routes.joinCommunity);
            },
            icon: const Icon(Icons.add_home_outlined),
            label: const Text('Add another property'),
          ),
        ],
      ),
    );
  }
}

class _PropertyCard extends ConsumerWidget {
  const _PropertyCard({required this.property, required this.selected});

  final Property property;
  final bool selected;

  /// Extra line under the flat: tenancy dates, rented out, or where the request stands.
  String? _status(Property p) {
    if (p.isPending) {
      return p.role == ResidentRole.family
          ? 'Waiting for the owner or tenant to approve'
          : 'Waiting for the community office to approve';
    }
    if (p.isRejected) return 'Request declined. You can ask again with "Add another property".';
    if (p.role == ResidentRole.tenant && p.leaseEnd != null) {
      return p.tenancyEnded ? 'Tenancy ended' : 'Tenancy ends ${Fmt.date(p.leaseEnd!)}';
    }
    if (p.role == ResidentRole.owner && !p.isResident) return 'You live elsewhere (rented out)';
    return null;
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final p = property;
    final status = _status(p);
    final warn = p.role == ResidentRole.tenant && p.tenancyEnded;
    return AppCard(
      borderColor: selected ? context.scheme.primary : null,
      onTap: p.isApproved
          ? () {
              ref.read(actionsProvider).selectUnit(p.id);
              Navigator.pop(context);
              context.showSnack('Switched to ${p.community}');
            }
          : null,
      child: Row(
        children: [
          IconBadge(icon: Icons.apartment_rounded, color: selected ? context.scheme.primary : context.palette.textMuted),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(p.community, style: context.text.titleSmall),
                const SizedBox(height: 2),
                Text('${p.shortLabel} · ${p.city} · ${p.currency}', style: context.text.bodySmall),
                if (status != null) ...[
                  const SizedBox(height: 2),
                  Text(status,
                      style: context.text.bodySmall?.copyWith(
                          color: warn ? context.palette.danger : context.palette.textMuted, fontStyle: FontStyle.italic)),
                ],
              ],
            ),
          ),
          const SizedBox(width: AppSpacing.sm),
          if (p.isApproved)
            StatusChip(label: p.role.label, tone: selected ? Tone.primary : Tone.neutral)
          else if (p.isRejected)
            const StatusChip(label: 'Declined', tone: Tone.danger)
          else
            StatusChip(label: p.isPending ? 'Pending' : p.status, tone: Tone.warning),
          // A declined request has nothing to cancel; asking again reopens it.
          if (p.isApproved || p.isPending)
            PopupMenuButton<String>(
              tooltip: 'More',
              onSelected: (_) => _leave(context, ref),
              itemBuilder: (_) => [
                PopupMenuItem(value: 'leave', child: Text(p.isPending ? 'Cancel request' : 'Move out of this flat')),
              ],
            ),
        ],
      ),
    );
  }

  Future<void> _leave(BuildContext context, WidgetRef ref) async {
    final p = property;
    final choice = await showDialog<_LeaveChoice>(context: context, builder: (_) => _LeaveDialog(property: p));
    if (choice == null || !context.mounted) return;
    final actions = ref.read(actionsProvider);
    if (choice == _LeaveChoice.moveRequest) {
      actions.selectUnit(p.id);
      Navigator.pop(context);
      context.push(Routes.moveRequest);
      return;
    }
    // The card disappears once the list refreshes, so keep the messenger to report the result.
    final messenger = ScaffoldMessenger.of(context);
    void snack(String m) => messenger
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(m)));
    try {
      await actions.leaveUnit(p.membershipId);
      snack(p.isPending ? 'Request cancelled' : 'You have moved out of ${p.shortLabel}');
    } catch (e) {
      snack(e.toString());
    }
  }
}

enum _LeaveChoice { leave, moveRequest }

class _LeaveDialog extends StatelessWidget {
  const _LeaveDialog({required this.property});

  final Property property;

  @override
  Widget build(BuildContext context) {
    final p = property;
    final pending = p.isPending;
    final primary = p.role != ResidentRole.family;
    return AlertDialog(
      title: Text(pending ? 'Cancel your request?' : 'Move out of ${p.shortLabel}?'),
      content: Text(pending
          ? 'Your request to join ${p.shortLabel} in ${p.community} will be withdrawn. You can ask again any time.'
          : [
              'You will no longer have access to this flat in the app. Your past records are kept.',
              if (primary) 'Your family members on this flat will be moved out too.',
              'Need the service lift or a clearance for moving your things? Raise a move-out request instead '
                  'and the office will move you out once it is completed.',
            ].join('\n\n')),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: Text(pending ? 'Keep request' : 'Not now')),
        if (!pending)
          TextButton(onPressed: () => Navigator.pop(context, _LeaveChoice.moveRequest), child: const Text('Move-out request')),
        FilledButton(
          style: FilledButton.styleFrom(backgroundColor: context.palette.danger),
          onPressed: () => Navigator.pop(context, _LeaveChoice.leave),
          child: Text(pending ? 'Cancel request' : 'Move out'),
        ),
      ],
    );
  }
}
