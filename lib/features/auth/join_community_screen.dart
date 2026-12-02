import 'dart:async';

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

/// Join a community: search -> tower -> unit -> role -> request (approved by management).
class JoinCommunityScreen extends ConsumerStatefulWidget {
  const JoinCommunityScreen({super.key, this.isOnboarding = false});

  final bool isOnboarding;

  @override
  ConsumerState<JoinCommunityScreen> createState() => _JoinCommunityScreenState();
}

class _JoinCommunityScreenState extends ConsumerState<JoinCommunityScreen> {
  Timer? _debounce;
  String _query = '';
  late Future<List<Community>> _results = _search('');
  Community? _community;
  Future<List<TowerOption>>? _towers;
  TowerOption? _tower;
  Future<List<UnitOption>>? _units;
  UnitOption? _unit;
  ResidentRole _role = ResidentRole.owner;
  DateTime? _leaseStart;
  DateTime? _leaseEnd;
  final _note = TextEditingController();
  bool _submitting = false;

  AppActions get _actions => ref.read(actionsProvider);

  Future<List<Community>> _search(String q) => _actions.searchCommunities(q);

  @override
  void dispose() {
    _debounce?.cancel();
    _note.dispose();
    super.dispose();
  }

  void _onQuery(String q) {
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 350), () => setState(() {
          _query = q;
          _results = _search(q);
        }));
  }

  void _pickCommunity(Community c) => setState(() {
        _community = c;
        _towers = _actions.towers(c.id);
        _tower = null;
        _unit = null;
        _units = null;
      });

  void _pickTower(TowerOption t) => setState(() {
        _tower = t;
        _unit = null;
        _units = _actions.units(_community!.id, t.id);
      });

  Future<void> _pickLeaseDate({required bool start}) async {
    final now = DateTime.now();
    final current = start ? _leaseStart : _leaseEnd;
    final initial = current ?? (start ? now : (_leaseStart ?? now).add(const Duration(days: 365)));
    final d = await showDatePicker(
      context: context,
      initialDate: initial,
      firstDate: DateTime(now.year - 10),
      lastDate: DateTime(now.year + 10),
      helpText: start ? 'Tenancy start' : 'Tenancy end',
    );
    if (d == null) return;
    setState(() {
      if (start) {
        _leaseStart = d;
      } else {
        _leaseEnd = d;
      }
    });
  }

  Future<void> _submit() async {
    if (_unit == null) {
      context.showSnack('Select your unit');
      return;
    }
    final tenant = _role == ResidentRole.tenant;
    if (tenant && _leaseStart != null && _leaseEnd != null && !_leaseEnd!.isAfter(_leaseStart!)) {
      context.showSnack('Tenancy end must be after the start date');
      return;
    }
    setState(() => _submitting = true);
    final approved = await runAction(context, () => _actions.joinUnit(_unit!.id, _role, note: _note.text.trim(),
        leaseStart: tenant ? _leaseStart : null, leaseEnd: tenant ? _leaseEnd : null));
    if (!mounted) return;
    setState(() => _submitting = false);
    if (approved == null) return;
    context.showSnack(approved
        ? 'Welcome to ${_community!.name}! You now have access.'
        : _role == ResidentRole.family
        ? 'Request sent. The flat\'s owner or tenant will be asked to approve it.'
        : 'Request sent to ${_community!.name} management for approval');
    context.go(Routes.home);
  }

  @override
  Widget build(BuildContext context) {
    return PopScope(
      canPop: _community == null,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) setState(() => _community = null);
      },
      child: Scaffold(
        appBar: AppBar(
          automaticallyImplyLeading: !widget.isOnboarding || _community != null,
          title: Text(_community == null ? 'Find your community' : 'Your unit'),
          actions: [
            if (widget.isOnboarding && _community == null)
              TextButton(onPressed: () => context.go(Routes.home), child: const Text('Skip')),
          ],
        ),
        body: _community == null ? _buildSearch() : _buildUnitForm(),
      ),
    );
  }

  Widget _buildSearch() {
    return ListView(
      padding: AppSpacing.screenAll,
      children: [
        Text('Search by community name or area to join as a resident.',
            style: context.text.bodyMedium?.copyWith(color: context.palette.textMuted)),
        const SizedBox(height: AppSpacing.lg),
        TextField(
          onChanged: _onQuery,
          decoration: const InputDecoration(hintText: 'Search communities', prefixIcon: Icon(Icons.search_rounded)),
        ),
        const SizedBox(height: AppSpacing.lg),
        FutureBuilder<List<Community>>(
          future: _results,
          builder: (context, snap) {
            if (snap.connectionState != ConnectionState.done) {
              return const SizedBox(height: 360, child: SkeletonList(count: 4, padding: EdgeInsets.zero));
            }
            if (snap.hasError) {
              return EmptyState(icon: Icons.cloud_off_rounded, title: "Couldn't search", message: '${snap.error}',
                  action: 'Retry', onAction: () => setState(() => _results = _search(_query)));
            }
            final list = snap.data!;
            if (list.isEmpty) {
              return const EmptyState(icon: Icons.search_off_rounded, title: 'No communities found',
                  message: 'Ask your community manager to onboard your building.');
            }
            return Column(
              children: [
                for (final c in list) ...[
                  AppCard(
                    onTap: () => _pickCommunity(c),
                    child: Row(
                      children: [
                        const IconBadge(icon: Icons.location_city_rounded),
                        const SizedBox(width: AppSpacing.md),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(c.name, style: context.text.titleSmall),
                              const SizedBox(height: 2),
                              Text(c.area, style: context.text.bodySmall),
                            ],
                          ),
                        ),
                        Icon(Icons.chevron_right_rounded, color: context.palette.textMuted),
                      ],
                    ),
                  ),
                  const SizedBox(height: AppSpacing.md),
                ],
              ],
            );
          },
        ),
      ],
    );
  }

  Widget _buildUnitForm() {
    final c = _community!;
    return ListView(
      padding: AppSpacing.screenAll,
      children: [
        AppCard(
          color: context.scheme.primary.withValues(alpha: 0.06),
          borderColor: context.scheme.primary.withValues(alpha: 0.2),
          child: Row(
            children: [
              const IconBadge(icon: Icons.location_city_rounded),
              const SizedBox(width: AppSpacing.md),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [Text(c.name, style: context.text.titleSmall), Text(c.area, style: context.text.bodySmall)],
                ),
              ),
              TextButton(onPressed: () => setState(() => _community = null), child: const Text('Change')),
            ],
          ),
        ),
        const SizedBox(height: AppSpacing.xl),
        LabeledField(
          label: 'Tower / Building',
          child: FutureBuilder<List<TowerOption>>(
            future: _towers,
            builder: (context, snap) => !snap.hasData
                ? (snap.hasError ? Text('${snap.error}') : const SkeletonLines(lines: 1))
                : snap.data!.isEmpty
                ? _NotSetUp(
                    message: '${c.name} hasn\'t added its towers and flats yet. '
                        'Please ask your community management to set them up, then try again.',
                  )
                : Wrap(
                    spacing: AppSpacing.sm,
                    runSpacing: AppSpacing.sm,
                    children: [
                      for (final t in snap.data!)
                        ChoiceChip(label: Text(t.name), selected: _tower?.id == t.id, onSelected: (_) => _pickTower(t)),
                    ],
                  ),
          ),
        ),
        if (_units != null)
          LabeledField(
            label: 'Unit / Flat number',
            child: FutureBuilder<List<UnitOption>>(
              future: _units,
              builder: (context, snap) => !snap.hasData
                  ? (snap.hasError ? Text('${snap.error}') : const SkeletonLines(lines: 1))
                  : snap.data!.isEmpty
                  ? _NotSetUp(message: '${_tower?.name ?? 'This tower'} has no flats open to join right now. '
                      'Flats still under construction are not listed. Please ask your community management.')
                  : DropdownMenu<UnitOption>(
                      expandedInsets: EdgeInsets.zero,
                      enableFilter: true,
                      requestFocusOnTap: true,
                      hintText: 'Search or select your unit',
                      leadingIcon: const Icon(Icons.door_front_door_outlined),
                      menuHeight: 320,
                      onSelected: (u) => setState(() => _unit = u),
                      dropdownMenuEntries: [
                        for (final u in snap.data!) DropdownMenuEntry(value: u, label: u.number),
                      ],
                    ),
            ),
          ),
        LabeledField(
          label: 'I am the',
          child: SegmentedButton<ResidentRole>(
            segments: [for (final r in ResidentRole.values) ButtonSegment(value: r, label: Text(r.label))],
            selected: {_role},
            onSelectionChanged: (s) => setState(() => _role = s.first),
          ),
        ),
        if (_role == ResidentRole.tenant)
          LabeledField(
            label: 'Tenancy start / end (optional)',
            child: Row(
              children: [
                Expanded(child: _DateBox(hint: 'Start date', value: _leaseStart, onTap: () => _pickLeaseDate(start: true))),
                const SizedBox(width: AppSpacing.md),
                Expanded(child: _DateBox(hint: 'End date', value: _leaseEnd, onTap: () => _pickLeaseDate(start: false))),
              ],
            ),
          ),
        LabeledField(
          label: 'Note (optional)',
          child: TextField(
            controller: _note,
            maxLines: 2,
            decoration: InputDecoration(
              hintText: _role == ResidentRole.family ? 'e.g. I am the owner\'s daughter' : 'Anything the office should know',
            ),
          ),
        ),
        const SizedBox(height: AppSpacing.sm),
        AppCard(
          color: context.palette.surfaceAlt,
          child: Row(
            children: [
              Icon(Icons.info_outline_rounded, color: context.palette.info),
              const SizedBox(width: AppSpacing.md),
              Expanded(
                child: Text(
                    _role == ResidentRole.family
                        ? 'The owner or tenant of this flat will be asked to approve your request in their app.'
                        : 'Your request will be verified by the community management. '
                            'You may be asked for ownership or tenancy documents.',
                    style: context.text.bodySmall),
              ),
            ],
          ),
        ),
        const SizedBox(height: AppSpacing.xl),
        GradientButton(label: 'Request to join', busy: _submitting, onPressed: _unit == null ? null : _submit),
      ],
    );
  }
}

/// Tappable date field (tenancy dates).
class _DateBox extends StatelessWidget {
  const _DateBox({required this.hint, required this.value, required this.onTap});

  final String hint;
  final DateTime? value;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => AppCard(
        onTap: onTap,
        child: Row(children: [
          Icon(Icons.calendar_today_rounded, size: 18, color: context.palette.textMuted),
          const SizedBox(width: AppSpacing.sm),
          Expanded(
            child: Text(value == null ? hint : Fmt.date(value!),
                style: context.text.bodyMedium?.copyWith(color: value == null ? context.palette.textMuted : null)),
          ),
        ]),
      );
}

/// Shown when a community has no towers, or a tower has no flats, yet.
class _NotSetUp extends StatelessWidget {
  const _NotSetUp({required this.message});

  final String message;

  @override
  Widget build(BuildContext context) => AppCard(
        color: context.palette.warning.withValues(alpha: 0.08),
        borderColor: context.palette.warning.withValues(alpha: 0.35),
        child: Row(children: [
          Icon(Icons.apartment_rounded, color: context.palette.warning),
          const SizedBox(width: AppSpacing.md),
          Expanded(child: Text(message, style: context.text.bodySmall?.copyWith(color: context.scheme.onSurface))),
        ]),
      );
}
