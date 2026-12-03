import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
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

IconData amenityIcon(String kind) => switch (kind) {
      'clubhouse' => Icons.celebration_rounded,
      'gym' => Icons.fitness_center_rounded,
      'pool' => Icons.pool_rounded,
      'court' => Icons.sports_tennis_rounded,
      'bbq' => Icons.outdoor_grill_rounded,
      _ => Icons.event_available_rounded,
    };

String _feeText(Amenity a) => a.fee > 0 ? '${Fmt.money(a.fee, a.currency)} per ${_slotText(a.slotMinutes)}' : 'Free';

String _slotText(int minutes) =>
    minutes % 60 == 0 ? (minutes == 60 ? 'hour' : '${minutes ~/ 60} hours') : '$minutes min';

String _ymd(DateTime d) =>
    '${d.year}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

/// Community amenities (clubhouse, gym, pool...) and this flat's bookings.
class AmenitiesScreen extends ConsumerWidget {
  const AmenitiesScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final bookings = ref.watch(amenityBookingsProvider).value ?? const <AmenityBooking>[];
    final upcoming = bookings.where((b) => b.isUpcoming).toList()..sort((a, b) => a.startsAt.compareTo(b.startsAt));
    final past = bookings.where((b) => !b.isUpcoming).take(10).toList();
    return Scaffold(
      appBar: AppBar(title: const Text('Book amenities')),
      body: RefreshIndicator(
        onRefresh: () async {
          ref.invalidate(amenityBookingsProvider);
          ref.invalidate(amenitiesProvider);
          await ref.read(amenitiesProvider.future);
        },
        child: AsyncView<List<Amenity>>(
          value: ref.watch(amenitiesProvider),
          onRetry: () => ref.invalidate(amenitiesProvider),
          data: (amenities) => ListView(
            padding: AppSpacing.screenAll,
            children: [
              if (amenities.isEmpty)
                const EmptyState(icon: Icons.event_available_outlined, title: 'Nothing to book yet',
                    message: 'When management adds the clubhouse, gym or other facilities, you can book them here.'),
              for (final (i, a) in amenities.indexed) ...[
                _AmenityCard(amenity: a).enter(i),
                const SizedBox(height: AppSpacing.md),
              ],
              if (upcoming.isNotEmpty) ...[
                const SectionHeader(title: 'Your upcoming bookings'),
                for (final b in upcoming) ...[_BookingCard(booking: b), const SizedBox(height: AppSpacing.sm)],
              ],
              if (past.isNotEmpty) ...[
                const SectionHeader(title: 'Past and cancelled'),
                for (final b in past) ...[_BookingCard(booking: b), const SizedBox(height: AppSpacing.sm)],
              ],
            ],
          ),
        ),
      ),
    );
  }
}

class _AmenityCard extends StatelessWidget {
  const _AmenityCard({required this.amenity});

  final Amenity amenity;

  @override
  Widget build(BuildContext context) {
    final a = amenity;
    return AppCard(
      onTap: () => context.push(Routes.amenity(a.id)),
      child: Row(
        children: [
          IconBadge(icon: amenityIcon(a.kind), color: context.scheme.primary),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(a.name, style: context.text.titleMedium),
                const SizedBox(height: 2),
                Text('${a.hours} · ${_feeText(a)}', style: context.text.bodySmall),
                if (a.requiresApproval)
                  Text('Management confirms each booking',
                      style: context.text.bodySmall?.copyWith(color: context.palette.warning)),
              ],
            ),
          ),
          const Icon(Icons.chevron_right_rounded),
        ],
      ),
    );
  }
}

class _BookingCard extends ConsumerWidget {
  const _BookingCard({required this.booking});

  final AmenityBooking booking;

  Future<void> _cancel(BuildContext context, WidgetRef ref) async {
    final b = booking;
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Cancel this booking?'),
        content: Text('${b.amenityName}, ${Fmt.date(b.date)}, ${b.timeRange}.'
            '${b.fee > 0 ? ' An unpaid bill for it is cancelled too.' : ''}'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Keep it')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Cancel booking')),
        ],
      ),
    );
    if (ok != true || !context.mounted) return;
    await runAction(context, () => ref.read(actionsProvider).cancelAmenityBooking(b.id), success: 'Booking cancelled');
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final b = booking;
    final tone = switch (b.status) {
      'confirmed' => Tone.success,
      'pending' => Tone.warning,
      'rejected' => Tone.danger,
      _ => Tone.neutral,
    };
    final label = b.status == 'pending' ? 'Waiting for approval' : b.statusLabel;
    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(amenityIcon(b.amenityKind), size: 20, color: context.palette.textMuted),
              const SizedBox(width: AppSpacing.sm),
              Expanded(child: Text(b.amenityName, style: context.text.titleSmall)),
              StatusChip(label: label, tone: tone),
            ],
          ),
          const SizedBox(height: AppSpacing.sm),
          Text('${Fmt.weekday(b.date)}, ${Fmt.date(b.date)} · ${b.timeRange}', style: context.text.bodyMedium),
          if (b.fee > 0)
            Text('${Fmt.money(b.fee, b.currency)}${b.invoiceNumber != null ? ' · bill ${b.invoiceNumber}' : ''}',
                style: context.text.bodySmall),
          if (b.reviewNote != null) Text('Note from management: ${b.reviewNote}', style: context.text.bodySmall),
          if (b.isUpcoming)
            Align(
              alignment: AlignmentDirectional.centerEnd,
              child: TextButton(onPressed: () => _cancel(context, ref), child: const Text('Cancel booking')),
            ),
        ],
      ),
    );
  }
}

/// Pick a day, then one or more back-to-back slots, and book.
class AmenityBookScreen extends ConsumerStatefulWidget {
  const AmenityBookScreen({super.key, required this.amenityId});

  final String amenityId;

  @override
  ConsumerState<AmenityBookScreen> createState() => _AmenityBookScreenState();
}

class _AmenityBookScreenState extends ConsumerState<AmenityBookScreen> {
  late DateTime _day = DateUtils.dateOnly(DateTime.now());
  int? _first; // selected slot range, indexes into the day's slots
  int? _last;
  int _guests = 1;
  bool _saving = false;
  final _note = TextEditingController();

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  void _pickDay(DateTime d) => setState(() {
        _day = d;
        _first = _last = null;
      });

  /// Tap a slot: start a new selection, or extend the current one by a neighbouring slot (up to [max]).
  void _tap(int i, List<AmenitySlot> slots, int max) {
    HapticFeedback.selectionClick();
    setState(() {
      final f = _first, l = _last;
      if (f == null || l == null) {
        _first = _last = i;
      } else if (i == l + 1 && l - f + 2 <= max) {
        _last = i;
      } else if (i == f - 1 && l - f + 2 <= max) {
        _first = i;
      } else if (i == f && f != l) {
        _first = f + 1;
      } else if (i == l && f != l) {
        _last = l - 1;
      } else if (i == f && f == l) {
        _first = _last = null;
      } else {
        _first = _last = i;
      }
    });
  }

  Future<void> _book(Amenity a, List<AmenitySlot> slots) async {
    final f = _first, l = _last;
    if (f == null || l == null) return;
    setState(() => _saving = true);
    final b = await runAction(
      context,
      () => ref.read(actionsProvider).bookAmenity(a.id, _ymd(_day), slots[f].start, slots[l].end,
          guests: _guests, note: _note.text.trim()),
    );
    if (!mounted) return;
    setState(() => _saving = false);
    if (b == null) {
      ref.invalidate(amenitySlotsProvider((a.id, _ymd(_day))));
      setState(() => _first = _last = null);
      return;
    }
    context.showSnack(b.status == 'pending'
        ? 'Request sent. You will be notified when management confirms it.'
        : b.fee > 0
            ? 'Booked. ${Fmt.money(b.fee, b.currency)} has been added to your bills.'
            : 'Booked. See you there!');
    context.pop();
  }

  @override
  Widget build(BuildContext context) {
    final amenities = ref.watch(amenitiesProvider);
    final a = amenities.value?.where((x) => x.id == widget.amenityId).firstOrNull;
    if (a == null) {
      return Scaffold(
        appBar: AppBar(),
        body: amenities.isLoading
            ? const Center(child: CircularProgressIndicator())
            : const EmptyState(icon: Icons.event_busy_outlined, title: 'Not available',
                message: 'This amenity is no longer open for booking.'),
      );
    }
    final slotsAsync = ref.watch(amenitySlotsProvider((a.id, _ymd(_day))));
    final slots = slotsAsync.value ?? const <AmenitySlot>[];
    final f = _first, l = _last;
    final chosen = f != null && l != null && l < slots.length ? l - f + 1 : 0;
    final total = a.fee * chosen;
    final today = DateUtils.dateOnly(DateTime.now());
    final days = [for (var i = 0; i <= a.advanceDays; i++) today.add(Duration(days: i))];

    return Scaffold(
      appBar: AppBar(title: Text(a.name)),
      bottomNavigationBar: SafeArea(
        child: Padding(
          padding: AppSpacing.screenAll,
          child: FilledButton(
            onPressed: chosen == 0 || _saving ? null : () => _book(a, slots),
            child: Text(chosen == 0
                ? 'Choose a time'
                : '${a.requiresApproval ? 'Request' : 'Book'} ${amenityTime(slots[f!].start)} to ${amenityTime(slots[l!].end)}'
                    '${total > 0 ? ' · ${Fmt.money(total, a.currency)}' : ''}'),
          ),
        ),
      ),
      body: ListView(
        padding: AppSpacing.screenAll,
        children: [
          AppCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    IconBadge(icon: amenityIcon(a.kind), color: context.scheme.primary),
                    const SizedBox(width: AppSpacing.md),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text('Open ${a.hours}', style: context.text.titleSmall),
                          Text(_feeText(a), style: context.text.bodySmall),
                        ],
                      ),
                    ),
                  ],
                ),
                if (a.description.isNotEmpty) ...[
                  const SizedBox(height: AppSpacing.sm),
                  Text(a.description, style: context.text.bodyMedium),
                ],
                const SizedBox(height: AppSpacing.sm),
                Text(
                  a.requiresApproval
                      ? 'Management confirms each booking. You will get a notification.'
                      : 'Bookings are confirmed straight away.',
                  style: context.text.bodySmall
                      ?.copyWith(color: a.requiresApproval ? context.palette.warning : context.palette.success),
                ),
              ],
            ),
          ),
          const SectionHeader(title: 'Day'),
          SizedBox(
            height: 68,
            child: ListView.separated(
              scrollDirection: Axis.horizontal,
              itemCount: days.length,
              separatorBuilder: (_, _) => const SizedBox(width: AppSpacing.sm),
              itemBuilder: (_, i) {
                final d = days[i];
                final on = d == _day;
                return _DayChip(
                  top: i == 0 ? 'Today' : i == 1 ? 'Tmrw' : Fmt.weekday(d),
                  bottom: Fmt.shortDate(d),
                  selected: on,
                  onTap: () => _pickDay(d),
                );
              },
            ),
          ),
          SectionHeader(
            title: 'Time',
            action: a.maxSlots > 1 ? 'Up to ${a.maxSlots} slots' : null,
          ),
          if (a.maxSlots > 1)
            Padding(
              padding: const EdgeInsets.only(bottom: AppSpacing.sm),
              child: Text('Tap a start time, then the next slots to book longer.', style: context.text.bodySmall),
            ),
          AsyncView<List<AmenitySlot>>(
            value: slotsAsync,
            compact: true,
            onRetry: () => ref.invalidate(amenitySlotsProvider((a.id, _ymd(_day)))),
            data: (slots) => slots.isEmpty
                ? Text('No slots on this day.', style: context.text.bodySmall)
                : Wrap(
                    spacing: AppSpacing.sm,
                    runSpacing: AppSpacing.sm,
                    children: [
                      for (final (i, s) in slots.indexed)
                        _SlotChip(
                          slot: s,
                          selected: f != null && l != null && i >= f && i <= l,
                          shared: a.bookingsPerSlot > 1,
                          onTap: s.available ? () => _tap(i, slots, a.maxSlots) : null,
                        ),
                    ],
                  ),
          ),
          const SectionHeader(title: 'Details'),
          AppCard(
            padding: const EdgeInsets.symmetric(horizontal: AppSpacing.lg, vertical: AppSpacing.xs),
            child: Row(
              children: [
                const Expanded(child: Text('People coming')),
                IconButton(
                  onPressed: _guests > 1 ? () => setState(() => _guests--) : null,
                  icon: const Icon(Icons.remove_circle_outline_rounded),
                ),
                Text('$_guests', style: context.text.titleMedium),
                IconButton(
                  onPressed: _guests < 200 ? () => setState(() => _guests++) : null,
                  icon: const Icon(Icons.add_circle_outline_rounded),
                ),
              ],
            ),
          ),
          const SizedBox(height: AppSpacing.md),
          TextField(
            controller: _note,
            maxLines: 2,
            decoration: const InputDecoration(hintText: 'Note for management (optional), e.g. birthday party'),
          ),
          if (a.rules.isNotEmpty) ...[
            const SectionHeader(title: 'Rules'),
            AppCard(child: Text(a.rules, style: context.text.bodyMedium)),
          ],
        ],
      ),
    );
  }
}

class _DayChip extends StatelessWidget {
  const _DayChip({required this.top, required this.bottom, required this.selected, required this.onTap});

  final String top;
  final String bottom;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final fg = selected ? context.scheme.onPrimary : context.scheme.onSurface;
    return Material(
      color: selected ? context.scheme.primary : context.scheme.surfaceContainerHighest,
      borderRadius: BorderRadius.circular(14),
      child: InkWell(
        borderRadius: BorderRadius.circular(14),
        onTap: onTap,
        child: SizedBox(
          width: 64,
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Text(top, style: context.text.labelMedium?.copyWith(color: fg)),
              Text(bottom, style: context.text.bodySmall?.copyWith(color: fg)),
            ],
          ),
        ),
      ),
    );
  }
}

class _SlotChip extends StatelessWidget {
  const _SlotChip({required this.slot, required this.selected, required this.shared, required this.onTap});

  final AmenitySlot slot;
  final bool selected;

  /// True when several flats can share the slot: shows how many places are left.
  final bool shared;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final off = onTap == null;
    final fg = selected
        ? context.scheme.onPrimary
        : off
            ? context.palette.textMuted
            : context.scheme.onSurface;
    final sub = off ? (slot.remaining == 0 ? 'Booked' : 'Closed') : shared ? '${slot.remaining} left' : null;
    return Material(
      color: selected
          ? context.scheme.primary
          : off
              ? context.scheme.surfaceContainerHighest.withValues(alpha: .5)
              : context.scheme.surfaceContainerHighest,
      borderRadius: BorderRadius.circular(12),
      child: InkWell(
        borderRadius: BorderRadius.circular(12),
        onTap: onTap,
        child: Container(
          width: 100,
          padding: const EdgeInsets.symmetric(vertical: AppSpacing.sm),
          child: Column(
            children: [
              Text(amenityTime(slot.start),
                  style: context.text.labelLarge?.copyWith(
                      color: fg, decoration: off ? TextDecoration.lineThrough : null)),
              if (sub != null) Text(sub, style: context.text.bodySmall?.copyWith(color: fg)),
            ],
          ),
        ),
      ),
    );
  }
}
