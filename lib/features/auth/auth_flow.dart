import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../app/router.dart';
import '../../core/config/app_config.dart';
import '../../core/utils/context_ext.dart';
import '../../data/guard.dart';
import '../../data/api/token_store.dart';
import '../../data/providers.dart';

/// After sign-in, the app the person chose on the login screen ("Sign in as"):
/// * Community admin: the management dashboard. Accounts that manage nothing are signed out with an explanation.
/// * Resident: their home (any approved or pending flat), else "join community", even if they also manage a
///   community. Guards without a flat go to the guard dashboard.
Future<void> goAfterSignIn(BuildContext context, WidgetRef ref) async {
  ref.invalidate(propertiesProvider);
  ref.invalidate(myRolesDetailProvider);
  final results = await Future.wait([ref.read(propertiesProvider.future), ref.read(myRolesProvider.future)]);
  final properties = results[0] as List;
  final roles = results[1] as Set<String>;
  if (!context.mounted) return;
  if (AppConfig.guardApp) {
    // Guard app: security staff only (admins / managers can also run the gate).
    if (roles.contains('guard') || roles.contains('admin') || roles.contains('manager') || roles.contains('platform_admin')) {
      context.go(Routes.guardHome);
    } else {
      await ref.read(sessionProvider.notifier).logout();
      if (!context.mounted) return;
      context.go(Routes.login);
      context.showSnack('This app is for security staff. Residents, please use the GlobaCity app.');
    }
    return;
  }
  final tokens = ref.read(tokenStoreProvider);
  if (tokens.signInAs == SignInAs.management) {
    if (canManage(roles)) {
      context.go(Routes.manageHome);
    } else {
      await ref.read(sessionProvider.notifier).logout();
      if (!context.mounted) return;
      context.go(Routes.login);
      context.showSnack(properties.isEmpty
          ? 'This account is not a community admin. Ask your platform admin for access.'
          : 'This account is not a community admin. Choose "Resident" to sign in to your home.');
    }
  } else if (properties.isEmpty && roles.contains('guard') && !canManage(roles)) {
    context.go(Routes.guardHome);
  } else {
    context.go(properties.isEmpty ? '${Routes.joinCommunity}?first=1' : Routes.home);
  }
}

/// Roles that can open the management area of the app.
bool canManage(Set<String> roles) =>
    roles.contains('admin') || roles.contains('manager') || roles.contains('platform_admin');

/// Moves between the resident and management parts of the app and remembers the choice for next time.
Future<void> switchAppTo(BuildContext context, WidgetRef ref, SignInAs to) async {
  await ref.read(tokenStoreProvider).saveSignInAs(to);
  if (context.mounted) context.go(to == SignInAs.management ? Routes.manageHome : Routes.home);
}
