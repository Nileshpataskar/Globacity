import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:qr_flutter/qr_flutter.dart';
import 'package:share_plus/share_plus.dart';

import '../../core/theme/app_spacing.dart';
import '../../core/utils/context_ext.dart';
import '../../core/utils/device.dart';
import '../../core/utils/formatters.dart';
import '../../core/widgets/widgets.dart';
import '../../data/models.dart';
import '../../data/providers.dart';

/// Gate pass: QR code + numeric code the guard verifies at the gate.
class PassScreen extends ConsumerStatefulWidget {
  const PassScreen({super.key, required this.visitorId});

  final String visitorId;

  @override
  ConsumerState<PassScreen> createState() => _PassScreenState();
}

class _PassScreenState extends ConsumerState<PassScreen> {
  /// The pass card, captured as an image so the guest receives the QR code itself, not only the text.
  final _card = GlobalKey();
  bool _sharing = false;

  Future<void> _share(Visitor v, String community) async {
    final text = 'Hi ${v.name}, your entry pass for $community (${v.unitLabel}). '
        'Show the QR code or entry code ${v.passCode} at the gate. '
        'Valid until ${v.validUntil == null ? '-' : Fmt.dateTime(v.validUntil!)}.';
    setState(() => _sharing = true);
    try {
      final boundary = _card.currentContext?.findRenderObject() as RenderRepaintBoundary?;
      final image = await boundary?.toImage(pixelRatio: 3);
      final bytes = await image?.toByteData(format: ui.ImageByteFormat.png);
      if (bytes == null) throw StateError('no image');
      await SharePlus.instance.share(ShareParams(
        text: text,
        subject: 'Gate pass',
        files: [XFile.fromData(bytes.buffer.asUint8List(), mimeType: 'image/png', name: 'gate-pass-${v.passCode}.png')],
      ));
    } catch (_) {
      // Image capture or file sharing not available: still send the code as text.
      if (mounted) await Device.share(context, text, subject: 'Gate pass');
    } finally {
      if (mounted) setState(() => _sharing = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final visitorId = widget.visitorId;
    final property = ref.watch(currentPropertyProvider).value;
    return Scaffold(
      appBar: AppBar(title: const Text('Gate pass')),
      body: AsyncView<Visitor>(
        value: ref.watch(visitorProvider(visitorId)),
        onRetry: () => ref.invalidate(visitorProvider(visitorId)),
        data: (v) => ListView(
          padding: AppSpacing.screenAll,
          children: [
            RepaintBoundary(
              key: _card,
              child: AppCard(
                padding: EdgeInsets.zero,
                child: Column(
                  children: [
                    Container(
                      width: double.infinity,
                      padding: const EdgeInsets.all(AppSpacing.lg),
                      decoration: BoxDecoration(gradient: LinearGradient(colors: context.palette.heroGradient)),
                      child: Column(
                        children: [
                          Text(property?.community ?? '', style: context.text.titleMedium?.copyWith(color: Colors.white)),
                          const SizedBox(height: 2),
                          Text('Invited by ${v.unitLabel}', style: context.text.bodySmall?.copyWith(color: Colors.white70)),
                        ],
                      ),
                    ),
                    Padding(
                      padding: const EdgeInsets.all(AppSpacing.xl),
                      child: Column(
                        children: [
                          Text(v.name, style: context.text.titleLarge, textAlign: TextAlign.center),
                          const SizedBox(height: AppSpacing.xs),
                          StatusChip(label: v.status == VisitorStatus.expected ? v.type.label : v.status.label,
                              icon: v.type.icon, tone: v.status == VisitorStatus.expected ? Tone.primary : v.status.tone),
                          if (v.passCode.isNotEmpty) ...[
                            const SizedBox(height: AppSpacing.xl),
                            Container(
                              padding: const EdgeInsets.all(AppSpacing.md),
                              decoration: BoxDecoration(color: Colors.white, borderRadius: AppRadius.fieldRadius,
                                  border: Border.all(color: context.palette.border)),
                              child: QrImageView(data: v.passCode, size: 200, backgroundColor: Colors.white),
                            ),
                            const SizedBox(height: AppSpacing.lg),
                            Text('Entry code', style: context.text.bodySmall),
                            const SizedBox(height: AppSpacing.xs),
                            GestureDetector(
                              onTap: () {
                                Clipboard.setData(ClipboardData(text: v.passCode));
                                context.showSnack('Code copied');
                              },
                              child: Text('${v.passCode.substring(0, 3)} ${v.passCode.substring(3)}',
                                  style: context.text.headlineMedium?.copyWith(letterSpacing: 4, color: context.scheme.primary)),
                            ),
                          ],
                        ],
                      ),
                    ),
                    const Divider(),
                    Padding(
                      padding: const EdgeInsets.symmetric(horizontal: AppSpacing.lg, vertical: AppSpacing.sm),
                      child: Column(
                        children: [
                          InfoRow(icon: Icons.calendar_today_rounded, label: 'Expected', value: Fmt.dateTime(v.time)),
                          if (v.validUntil != null)
                            InfoRow(icon: Icons.timer_outlined, label: 'Valid until', value: Fmt.dateTime(v.validUntil!)),
                          if (v.guests > 1) InfoRow(icon: Icons.groups_outlined, label: 'Guests', value: '${v.guests}'),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ),
            const SizedBox(height: AppSpacing.lg),
            Text('Share this QR code or entry code with your visitor. The guard scans or types it at the gate.',
                textAlign: TextAlign.center, style: context.text.bodySmall),
            const SizedBox(height: AppSpacing.xl),
            FilledButton.icon(
              onPressed: _sharing || v.passCode.isEmpty ? null : () => _share(v, property?.community ?? 'our community'),
              icon: _sharing
                  ? const SizedBox.square(dimension: 18, child: CircularProgressIndicator(strokeWidth: 2))
                  : const Icon(Icons.share_rounded),
              label: const Text('Share pass with QR code'),
            ),
          ],
        ),
      ),
    );
  }
}
