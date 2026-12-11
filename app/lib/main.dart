// Lighting Desk: the phone remote for Peter's lighting desk. Three tabs (Home, Room, Palettes), each with its
// own stack of pages, so going deeper slides in and the tab bar stays put.
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'connect.dart';
import 'desk.dart';
import 'home.dart';
import 'palettes.dart';
import 'power_widget.dart';
import 'room.dart';
import 'theme.dart';

final desk = Desk();

/// Which tab is showing (0 Home, 1 Room, 2 Palettes).
final tabShown = ValueNotifier<int>(0);

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  SystemChrome.setSystemUIOverlayStyle(const SystemUiOverlayStyle(
    statusBarColor: Colors.transparent,
    statusBarIconBrightness: Brightness.light,
    systemNavigationBarColor: C.tabbar,
    systemNavigationBarIconBrightness: Brightness.light,
  ));
  PowerWidgetSync(desk);     // the home-screen widget kept right while the app is open
  desk.start();
  // The most used palettes keep their places while he's looking (Desk.usedPalettes); they're worked out again when
  // a tab is opened and when the app comes back to the front.
  tabShown.addListener(desk.refreshUsedPalettes);
  AppLifecycleListener(onResume: desk.refreshUsedPalettes);
  runApp(const DeskApp());
}

class DeskApp extends StatelessWidget {
  const DeskApp({super.key});
  @override
  Widget build(BuildContext context) => MaterialApp(
        title: 'Lighting Desk',
        debugShowCheckedModeBanner: false,
        theme: buildTheme(),
        darkTheme: buildTheme(),
        themeMode: ThemeMode.dark,
        home: ListenableBuilder(
          listenable: desk,
          builder: (context, _) => desk.state.isEmpty ? ConnectScreen(desk: desk) : const Shell(),
        ),
      );
}

class Shell extends StatefulWidget {
  const Shell({super.key});
  @override
  State<Shell> createState() => _ShellState();
}

class _ShellState extends State<Shell> {
  int tab = 0;
  final keys = [GlobalKey<NavigatorState>(), GlobalKey<NavigatorState>(), GlobalKey<NavigatorState>()];

  void _go(int t) {
    if (t == tab) {
      keys[t].currentState?.popUntil((r) => r.isFirst); // tapping the open tab goes back to its top
    } else {
      setState(() => tab = t);
      tabShown.value = t;
    }
  }

  Widget _stack(int i, Widget root) => Navigator(
        key: keys[i],
        onGenerateRoute: (_) => MaterialPageRoute(builder: (_) => root),
      );

  @override
  Widget build(BuildContext context) {
    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (didPop, _) async {
        if (didPop) return;
        final nav = keys[tab].currentState;
        if (nav != null && nav.canPop()) {
          nav.pop();
        } else if (tab != 0) {
          setState(() => tab = 0);
          tabShown.value = 0;
        } else {
          SystemNavigator.pop();
        }
      },
      child: Scaffold(
        body: SafeArea(
          bottom: false,
          child: Column(children: [
            ListenableBuilder(listenable: desk, builder: (_, _) => LinkBanner(desk: desk)),
            Expanded(
              child: IndexedStack(index: tab, children: [
                _stack(0, HomePage(desk: desk)),
                _stack(1, RoomPage(desk: desk)),
                _stack(2, PalettesPage(desk: desk)),
              ]),
            ),
          ]),
        ),
        bottomNavigationBar: _TabBar(current: tab, onTap: _go),
      ),
    );
  }
}

class _TabBar extends StatelessWidget {
  final int current;
  final ValueChanged<int> onTap;
  const _TabBar({required this.current, required this.onTap});
  @override
  Widget build(BuildContext context) {
    const items = [(Icons.home_outlined, 'Home'), (Icons.light_mode_outlined, 'Room'), (Icons.palette_outlined, 'Palettes')];
    return Container(
      decoration: const BoxDecoration(color: C.tabbar, border: Border(top: BorderSide(color: Color(0xFF22252D)))),
      child: SafeArea(
        top: false,
        child: SizedBox(
          height: 62,
          child: Row(children: [
            for (var i = 0; i < items.length; i++)
              Expanded(
                child: Semantics(
                  button: true,
                  selected: i == current,
                  child: GestureDetector(
                    behavior: HitTestBehavior.opaque,
                    onTap: () => onTap(i),
                    child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
                      Icon(items[i].$1, size: 22, color: i == current ? C.accent : C.muted),
                      const SizedBox(height: 3),
                      Text(items[i].$2,
                          style: body(12, weight: i == current ? FontWeight.w700 : FontWeight.w400, color: i == current ? C.accent : C.muted)),
                      // The open tab also gets a bar under it, so it doesn't rely on colour.
                      Container(
                        margin: const EdgeInsets.only(top: 3),
                        width: 18,
                        height: 2,
                        color: i == current ? C.accent : Colors.transparent,
                      ),
                    ]),
                  ),
                ),
              ),
          ]),
        ),
      ),
    );
  }
}
