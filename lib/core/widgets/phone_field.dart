import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../data/models.dart';
import '../../data/providers.dart';
import '../theme/app_spacing.dart';
import '../utils/context_ext.dart';

/// Phone number with a country picker: tap the flag to change country, type only the local digits.
///
/// [controller] always holds the full international number ("+971501234567"), or "" when empty, so callers read
/// `controller.text` as before. The default country is the signed-in user's own; a pasted "+971 50…" or
/// "00971…" switches the country by itself, and a leading trunk 0 ("050…") is dropped.
class PhoneField extends ConsumerStatefulWidget {
  const PhoneField({super.key, required this.controller, this.label = 'Mobile number', this.required = false});

  final TextEditingController controller;

  /// Shown inside the field; null when a surrounding LabeledField already names it.
  final String? label;
  final bool required;

  @override
  ConsumerState<PhoneField> createState() => _PhoneFieldState();
}

/// The country whose dialling code [number] starts with (longest match), or null.
CountryOption? countryOfNumber(String number, List<CountryOption> countries) {
  final n = number.replaceAll(RegExp(r'[^\d+]'), '').replaceFirst(RegExp(r'^00'), '+');
  if (!n.startsWith('+')) return null;
  final sorted = [...countries]..sort((a, b) => b.phoneCode.length.compareTo(a.phoneCode.length));
  for (final c in sorted) {
    if (n.startsWith(c.phoneCode)) return c;
  }
  return null;
}

class _PhoneFieldState extends ConsumerState<PhoneField> {
  final _digits = TextEditingController();
  CountryOption? _country;
  bool _parsed = false;

  @override
  void dispose() {
    _digits.dispose();
    super.dispose();
  }

  /// Splits the incoming full number once the country list is known.
  void _init(List<CountryOption> countries) {
    if (_parsed || countries.isEmpty) return;
    _parsed = true;
    final initial = widget.controller.text.trim();
    final match = countryOfNumber(initial, countries);
    final mine = countryOfNumber(ref.read(sessionProvider)?.phone ?? '', countries);
    _country = match ?? mine ?? countries.first;
    if (match != null) {
      _digits.text = initial
          .replaceAll(RegExp(r'[^\d+]'), '')
          .replaceFirst(RegExp(r'^00'), '+')
          .substring(match.phoneCode.length);
    } else if (initial.isNotEmpty) {
      _digits.text = initial.replaceAll(RegExp(r'\D'), '');
    }
  }

  void _emit() {
    final d = _digits.text;
    widget.controller.text = d.isEmpty || _country == null ? '' : '${_country!.phoneCode}$d';
  }

  void _typed(String raw, List<CountryOption> countries) {
    // A pasted full number switches the country.
    if (RegExp(r'^\s*(\+|00)').hasMatch(raw)) {
      final c = countryOfNumber(raw, countries);
      if (c != null) {
        final all = raw.replaceAll(RegExp(r'[^\d+]'), '').replaceFirst(RegExp(r'^00'), '+');
        setState(() => _country = c);
        _setDigits(all.substring(c.phoneCode.length));
        return;
      }
    }
    var d = raw.replaceAll(RegExp(r'\D'), '');
    final max = _country?.length ?? 15;
    if (d.length > max && d.startsWith('0')) d = d.replaceFirst(RegExp(r'^0+'), ''); // trunk prefix, e.g. 050…
    if (d.length > max) d = d.substring(0, max);
    if (d != raw) _setDigits(d);
    _emit();
    setState(() {});
  }

  void _setDigits(String d) {
    final max = _country?.length ?? 15;
    final v = d.length > max ? d.substring(0, max) : d;
    _digits.value = TextEditingValue(
      text: v,
      selection: TextSelection.collapsed(offset: v.length),
    );
    _emit();
  }

  Future<void> _pickCountry(List<CountryOption> countries) async {
    final picked = await showModalBottomSheet<CountryOption>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (_) => _CountrySheet(countries: countries, selected: _country),
    );
    if (picked != null) {
      setState(() => _country = picked);
      _setDigits(_digits.text);
    }
  }

  @override
  Widget build(BuildContext context) {
    final countries = ref.watch(countriesProvider).value ?? const <CountryOption>[];
    _init(countries);
    final c = _country;
    final max = c?.length ?? 15;
    return TextFormField(
      controller: _digits,
      keyboardType: TextInputType.phone,
      inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9+ \-()]'))],
      onChanged: (v) => _typed(v, countries),
      decoration: InputDecoration(
        labelText: widget.label,
        hintText: '$max digits',
        counterText: _digits.text.isEmpty ? null : '${_digits.text.length}/$max',
        prefixIcon: InkWell(
          onTap: countries.isEmpty ? null : () => _pickCountry(countries),
          borderRadius: BorderRadius.circular(12),
          child: Padding(
            padding: const EdgeInsetsDirectional.only(start: AppSpacing.md, end: AppSpacing.xs),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(c == null ? '…' : '${c.flag} ${c.phoneCode}', style: context.text.titleSmall),
                const Icon(Icons.arrow_drop_down_rounded),
              ],
            ),
          ),
        ),
        prefixIconConstraints: const BoxConstraints(minWidth: 0, minHeight: 0),
      ),
      validator: (_) {
        final d = _digits.text;
        if (d.isEmpty) return widget.required ? 'Required' : null;
        if (c != null && d.length != c.length) return '${c.name} numbers have ${c.length} digits';
        return null;
      },
    );
  }
}

class _CountrySheet extends StatefulWidget {
  const _CountrySheet({required this.countries, required this.selected});

  final List<CountryOption> countries;
  final CountryOption? selected;

  @override
  State<_CountrySheet> createState() => _CountrySheetState();
}

class _CountrySheetState extends State<_CountrySheet> {
  String _q = '';

  @override
  Widget build(BuildContext context) {
    final q = _q.toLowerCase();
    final list =
        widget.countries
            .where(
              (c) =>
                  q.isEmpty || c.name.toLowerCase().contains(q) || c.phoneCode.contains(q) || c.iso2.toLowerCase() == q,
            )
            .toList()
          ..sort((a, b) => a.name.compareTo(b.name));
    return SizedBox(
      height: MediaQuery.of(context).size.height * .7,
      child: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(AppSpacing.lg, 0, AppSpacing.lg, AppSpacing.sm),
            child: TextField(
              autofocus: true,
              decoration: const InputDecoration(
                hintText: 'Search country or code',
                prefixIcon: Icon(Icons.search_rounded),
              ),
              onChanged: (v) => setState(() => _q = v.trim()),
            ),
          ),
          Expanded(
            child: ListView.builder(
              itemCount: list.length,
              itemBuilder: (_, i) {
                final c = list[i];
                return ListTile(
                  leading: Text(c.flag, style: const TextStyle(fontSize: 24)),
                  title: Text(c.name),
                  trailing: Text(c.phoneCode, style: context.text.titleSmall),
                  selected: c.iso2 == widget.selected?.iso2,
                  onTap: () => Navigator.pop(context, c),
                );
              },
            ),
          ),
        ],
      ),
    );
  }
}
