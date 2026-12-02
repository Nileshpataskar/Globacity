import '../../core/utils/device.dart';
import 'package:image_picker/image_picker.dart' show XFile;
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

/// Move-in / move-out permit request (reviewed by management), plus the requests already raised for this flat.
/// Once the office marks a move-out as completed, the resident is moved out of the flat.
class MoveRequestScreen extends ConsumerStatefulWidget {
  const MoveRequestScreen({super.key});

  @override
  ConsumerState<MoveRequestScreen> createState() => _MoveRequestScreenState();
}

class _MoveRequestScreenState extends ConsumerState<MoveRequestScreen> {
  bool _moveIn = true;
  DateTime _date = DateTime.now().add(const Duration(days: 7));
  bool _serviceLift = true;
  bool _saving = false;
  final _company = TextEditingController();
  final _notes = TextEditingController();
  final Map<String, XFile> _docs = {};

  static const _docTypes = ['ID card / Passport', 'Tenancy contract', 'Title deed (owners)', 'Moving company licence'];

  @override
  void dispose() {
    _company.dispose();
    _notes.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    setState(() => _saving = true);
    final created = await runAction(context, () => ref.read(actionsProvider).requestMove({
          'move_type': _moveIn ? 'move_in' : 'move_out',
          'move_date': _date.toIso8601String().substring(0, 10),
          'moving_company': _company.text.trim(),
          'service_lift': _serviceLift,
          'notes': _notes.text.trim(),
        }, documents: _docs), success: 'Request submitted. Management will confirm shortly.');
    if (!mounted) return;
    setState(() => _saving = false);
    if (created == null) return;
    if (created.isMoveOut && created.hasDues) {
      final pay = await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: const Text('Unpaid dues on this flat'),
          content: Text('${_duesMessage(created.duesAmount!, created.duesCurrency)}\n\n'
              'Once the office marks the move-out as completed, you will be moved out of the flat.'),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Later')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Pay now')),
          ],
        ),
      );
      if (!mounted) return;
      if (pay == true) {
        context.go(Routes.payments);
        return;
      }
    }
    context.pop();
  }

  @override
  Widget build(BuildContext context) {
    final property = ref.watch(currentPropertyProvider).value;
    return Scaffold(
      appBar: AppBar(title: const Text('Move in / out request')),
      bottomNavigationBar: SafeArea(
        child: Padding(
          padding: AppSpacing.screenAll,
          child: FilledButton(onPressed: _saving ? null : _submit, child: const Text('Submit request')),
        ),
      ),
      body: ListView(
        padding: AppSpacing.screenAll,
        children: [
          SegmentedButton<bool>(
            segments: const [
              ButtonSegment(value: true, label: Text('Move in'), icon: Icon(Icons.login_rounded)),
              ButtonSegment(value: false, label: Text('Move out'), icon: Icon(Icons.logout_rounded)),
            ],
            selected: {_moveIn},
            onSelectionChanged: (s) => setState(() => _moveIn = s.first),
          ),
          if (!_moveIn) ...[
            const SizedBox(height: AppSpacing.lg),
            const _MoveOutNotice(),
          ],
          const SizedBox(height: AppSpacing.xl),
          AppCard(
            padding: const EdgeInsets.symmetric(horizontal: AppSpacing.lg, vertical: AppSpacing.sm),
            child: Column(
              children: [
                InfoRow(icon: Icons.apartment_rounded, label: 'Unit',
                    value: property == null ? '-' : '${property.community}, ${property.shortLabel}'),
                InfoRow(icon: Icons.badge_outlined, label: 'Requested by', value: ref.watch(userProvider).name),
              ],
            ),
          ),
          const SizedBox(height: AppSpacing.lg),
          LabeledField(
            label: 'Preferred date',
            child: AppCard(
              onTap: () async {
                final d = await showDatePicker(context: context, initialDate: _date, firstDate: DateTime.now(),
                    lastDate: DateTime.now().add(const Duration(days: 120)));
                if (d != null) setState(() => _date = d);
              },
              child: Row(
                children: [
                  Icon(Icons.calendar_today_rounded, size: 18, color: context.palette.textMuted),
                  const SizedBox(width: AppSpacing.sm),
                  Text(Fmt.date(_date)),
                ],
              ),
            ),
          ),
          LabeledField(
            label: 'Moving company',
            child: TextField(controller: _company,
                decoration: const InputDecoration(hintText: 'Company name', prefixIcon: Icon(Icons.local_shipping_outlined))),
          ),
          LabeledField(
            label: 'Notes',
            child: TextField(controller: _notes, maxLines: 2, decoration: const InputDecoration(hintText: 'Anything management should know')),
          ),
          AppCard(
            padding: EdgeInsets.zero,
            child: SwitchListTile(
              value: _serviceLift,
              onChanged: (v) => setState(() => _serviceLift = v),
              title: const Text('Reserve service lift'),
              subtitle: const Text('4-hour slot, refundable deposit may apply'),
            ),
          ),
          const SectionHeader(title: 'Documents'),
          for (final d in _docTypes) ...[
            AppCard(
              padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md, vertical: AppSpacing.sm),
              onTap: () async {
                if (_docs.containsKey(d)) {
                  setState(() => _docs.remove(d));
                  return;
                }
                final photo = await Device.pickImage(context);
                if (photo != null) setState(() => _docs[d] = photo);
              },
              child: Row(
                children: [
                  if (_docs[d] != null) PickedThumb(file: _docs[d]!, size: 40)
                  else Icon(Icons.upload_file_rounded, color: context.palette.textMuted),
                  const SizedBox(width: AppSpacing.md),
                  Expanded(child: Text(d, style: context.text.bodyMedium)),
                  Text(_docs.containsKey(d) ? 'Remove' : 'Upload',
                      style: context.text.labelMedium?.copyWith(color: _docs.containsKey(d) ? context.palette.danger : context.scheme.primary)),
                ],
              ),
            ),
            const SizedBox(height: AppSpacing.sm),
          ],
          const _MyMoveRequests(),
        ],
      ),
    );
  }
}

String _duesMessage(double amount, String? currency) =>
    'You have ${Fmt.money(amount, currency)} unpaid on this flat. Clear it before moving out so the office can approve.';

/// Unpaid dues warning with a shortcut to payments.
class _DuesWarning extends StatelessWidget {
  const _DuesWarning({required this.amount, this.currency});

  final double amount;
  final String? currency;

  @override
  Widget build(BuildContext context) => AppCard(
        color: context.palette.warning.withValues(alpha: 0.08),
        borderColor: context.palette.warning.withValues(alpha: 0.35),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Icon(Icons.receipt_long_rounded, color: context.palette.warning),
              const SizedBox(width: AppSpacing.md),
              Expanded(child: Text(_duesMessage(amount, currency), style: context.text.bodySmall)),
            ]),
            Align(
              alignment: AlignmentDirectional.centerEnd,
              child: TextButton(onPressed: () => context.go(Routes.payments), child: const Text('Go to payments')),
            ),
          ],
        ),
      );
}

/// Shown while "Move out" is selected: what completing it does, and any unpaid dues.
class _MoveOutNotice extends ConsumerWidget {
  const _MoveOutNotice();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final dues = ref.watch(duesSummaryProvider).value;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        AppCard(
          color: context.palette.surfaceAlt,
          child: Row(children: [
            Icon(Icons.info_outline_rounded, color: context.palette.info),
            const SizedBox(width: AppSpacing.md),
            Expanded(
              child: Text('Once the office marks your move-out as completed, you will be moved out of this flat '
                  'in the app. Owners and tenants take their family members on the flat with them.',
                  style: context.text.bodySmall),
            ),
          ]),
        ),
        if (dues != null && dues.outstanding > 0) ...[
          const SizedBox(height: AppSpacing.md),
          _DuesWarning(amount: dues.outstanding, currency: dues.currency),
        ],
      ],
    );
  }
}

/// Requests already raised for this flat.
class _MyMoveRequests extends ConsumerWidget {
  const _MyMoveRequests();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final requests = ref.watch(moveRequestsProvider);
    final items = requests.value;
    if (requests.hasError || (items != null && items.isEmpty)) return const SizedBox.shrink();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const SectionHeader(title: 'Your requests'),
        if (items == null)
          const SkeletonLines()
        else
          for (final m in items) ...[_MoveRequestCard(request: m), const SizedBox(height: AppSpacing.sm)],
      ],
    );
  }
}

class _MoveRequestCard extends ConsumerWidget {
  const _MoveRequestCard({required this.request});

  final MoveRequest request;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final m = request;
    final open = m.status == 'pending' || m.status == 'approved';
    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(children: [
            IconBadge(icon: m.isMoveOut ? Icons.logout_rounded : Icons.login_rounded, size: 40),
            const SizedBox(width: AppSpacing.md),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(m.isMoveOut ? 'Move out' : 'Move in', style: context.text.titleSmall),
                Text('${m.unitLabel} · ${Fmt.date(m.moveDate)}', style: context.text.bodySmall),
              ]),
            ),
            StatusChip(label: m.statusLabel, tone: m.tone),
          ]),
          if (m.reviewNote.isNotEmpty) ...[
            const SizedBox(height: AppSpacing.sm),
            Text('Office: ${m.reviewNote}', style: context.text.bodySmall),
          ],
          if (m.isMoveOut && open) ...[
            const SizedBox(height: AppSpacing.sm),
            Text('When the office marks this as completed, you will be moved out of the flat.',
                style: context.text.bodySmall?.copyWith(color: context.palette.textMuted)),
          ],
          if (m.isMoveOut && open && m.hasDues) ...[
            const SizedBox(height: AppSpacing.sm),
            _DuesWarning(amount: m.duesAmount!, currency: m.duesCurrency),
          ],
          if (m.isPending)
            Align(
              alignment: AlignmentDirectional.centerEnd,
              child: TextButton(
                style: TextButton.styleFrom(foregroundColor: context.palette.danger),
                onPressed: () => runAction(context, () => ref.read(actionsProvider).cancelMoveRequest(m.id),
                    success: 'Request cancelled'),
                child: const Text('Cancel request'),
              ),
            ),
        ],
      ),
    );
  }
}
