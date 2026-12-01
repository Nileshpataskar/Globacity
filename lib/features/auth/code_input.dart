import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../core/theme/app_spacing.dart';
import '../../core/utils/context_ext.dart';

/// Six boxes for a one-time code (SMS or authenticator app), backed by a hidden text field.
class CodeInput extends StatelessWidget {
  const CodeInput({super.key, required this.controller, required this.focusNode, this.onSubmitted, this.hasError = false});

  final TextEditingController controller;
  final FocusNode focusNode;

  /// Called with the code when the keyboard's done key is pressed and all 6 digits are entered.
  final ValueChanged<String>? onSubmitted;

  /// Red borders, e.g. after a wrong code.
  final bool hasError;

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: () => focusNode.requestFocus(),
      child: ListenableBuilder(
        listenable: Listenable.merge([controller, focusNode]),
        builder: (context, _) {
          final code = controller.text;
          return Stack(
            children: [
              Opacity(
                opacity: 0,
                child: TextField(
                  controller: controller,
                  focusNode: focusNode,
                  autofocus: true,
                  keyboardType: TextInputType.number,
                  autofillHints: const [AutofillHints.oneTimeCode],
                  inputFormatters: [FilteringTextInputFormatter.digitsOnly, LengthLimitingTextInputFormatter(6)],
                  onSubmitted: (_) => code.length == 6 ? onSubmitted?.call(code) : null,
                ),
              ),
              Row(
                children: List.generate(6, (i) {
                  final filled = i < code.length;
                  final active = i == code.length && focusNode.hasFocus;
                  final color = hasError
                      ? context.palette.danger
                      : active || filled
                          ? context.scheme.primary
                          : context.palette.border;
                  return Expanded(
                    child: Container(
                      height: 56,
                      margin: EdgeInsetsDirectional.only(end: i == 5 ? 0 : AppSpacing.sm),
                      alignment: Alignment.center,
                      decoration: BoxDecoration(
                        color: context.scheme.surface,
                        borderRadius: AppRadius.fieldRadius,
                        border: Border.all(color: color, width: active ? 1.8 : 1),
                      ),
                      child: Text(filled ? code[i] : '', style: context.text.headlineSmall),
                    ),
                  );
                }),
              ),
            ],
          );
        },
      ),
    );
  }
}
