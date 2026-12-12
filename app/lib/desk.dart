// The link to the lighting desk: finds it (home network first, then Tailscale), keeps the state it pushes,
// and sends the same messages as web/app.js. Things the desk doesn't keep (groups made on this phone, what
// you're controlling) are remembered on the phone.
import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

import 'colours.dart';

typedef J = Map<String, dynamic>;

enum Link { searching, connected, unreachable }

const modeNames = {'living': 'Living', 'music': 'Music'};

/// What the controls point at: everything, a room, a group, a fixture or one bulb.
class Scope {
  final String kind; // all | room | group | fixture | bulb
  final String id;
  const Scope(this.kind, this.id);
  static const all = Scope('all', 'all');
  @override
  bool operator ==(Object other) => other is Scope && other.kind == kind && other.id == id;
  @override
  int get hashCode => Object.hash(kind, id);
  String encode() => '$kind:$id';
  static Scope decode(String? s) {
    if (s == null || !s.contains(':')) return all;
    final i = s.indexOf(':');
    return Scope(s.substring(0, i), s.substring(i + 1));
  }
}

/// What a light that isn't answering shows, in words (Peter is colour blind: never colour alone), in one place for
/// every screen. "Looking for it" while the desk is searching the network for it (the desk's "finding": a WLED light
/// with a known MAC, 7 Dec), so a light the router moved reads as on its way back, not broken. Null when it answers.
String? notAnswering(Map<String, dynamic>? light) {
  if (light == null || light['online'] != false) return null;
  return light['finding'] == true ? 'Not responding · looking for it' : 'Not responding';
}

// The same for a fixture of several lights (a room row): not answering when none of them answers, and looking for
// it when the desk is looking for any of them, not only the first (review of PR 29, 7 Dec).
String? notAnsweringOf(List<Map<String, dynamic>> lights) {
  if (lights.isEmpty || lights.any((l) => l['online'] != false)) return null;
  return notAnswering(lights.firstWhere((l) => l['finding'] == true, orElse: () => lights.first));
}

class Desk extends ChangeNotifier {
  // Where to look for the desk: the Raspberry Pi. Both can be changed on the Connection page. The addresses are the
  // house's own, built in from house.json (scripts/install-app.ps1: --dart-define-from-file; the tests use
  // house.example.json).
  static const defaultHome = '${String.fromEnvironment('desk_wifi')}:8000';
  static const defaultRemote = String.fromEnvironment('desk_tailscale');
  // Also tried on the home network, at the same time: the Pi's cable address (defaultHome is its Wi-Fi, whose chip can
  // crash), so the app finds the desk on either without changing anything.
  static const otherHomes = ['${String.fromEnvironment('desk_cable')}:8000'];

  SharedPreferences? _prefs;
  String home = defaultHome, remote = defaultRemote;
  Link link = Link.searching;
  String via = '';            // "home network" or "Tailscale"
  String lastError = '';
  Uri? _web;                  // the desk's own address for its /api calls (http or https, as the link)
  /// "Record tonight" as the desk last said: {on, parts: {bulbs, bar, line}, until, sizes_mb, error?}; null until asked.
  J? recordTonight;

  J state = {};
  J library = {'colours': [], 'categories': []};
  WebSocketChannel? _ch;
  StreamSubscription? _sub;
  Timer? _retry;
  int _attempt = 0;
  int _search = 0;            // the latest search for the desk; an older one still finishing changes nothing
  bool _disposed = false;

  /// Called with a new vibe's id when the desk has saved it.
  void Function(String? id)? onVibeSaved;
  /// Called when the desk has saved a colour of yours (with the name it got) or tried to delete one (with the
  /// names of your palettes that still use it: then it wasn't deleted).
  void Function(String name)? onColourSaved;
  void Function(String name, List<String> usedIn)? onColourDeleted;
  /// Called with the desk's suggested orders for a palette being made: {colours, why, same, options: [{key, name,
  /// why, colours, same}]} (an older desk sends only the first, without options).
  void Function(J suggestion)? onPaletteSuggested;

  // Remembered on this phone.
  Scope scope = Scope.all;
  List<J> myGroups = [];
  /// Moments: bring them back with their own fade (null) or always this many seconds.
  num? fadeOverride;

  Future<void> start() async {
    try {
      _prefs = await SharedPreferences.getInstance();
      home = _prefs!.getString('home') ?? defaultHome;
      remote = _prefs!.getString('remote') ?? defaultRemote;
      scope = Scope.decode(_prefs!.getString('scope'));
      _prefs!.remove('recent'); // (the phone's old recent palettes: the desk counts what's used now)
      final f = _prefs!.getString('fadeOverride');
      fadeOverride = f == null ? null : num.tryParse(f);
      final g = _prefs!.getString('groups');
      if (g != null) myGroups = List<J>.from((jsonDecode(g) as List).map((e) => Map<String, dynamic>.from(e as Map)));
    } catch (_) {/* storage unavailable: defaults are fine */}
    connect();
  }

  Future<void> setAddresses(String h, String r) async {
    home = h.trim().isEmpty ? defaultHome : h.trim();
    remote = r.trim().isEmpty ? defaultRemote : r.trim();
    await _prefs?.setString('home', home);
    await _prefs?.setString('remote', remote);
    reconnect();
  }

  void reconnect() {
    _attempt = 0;
    _close();
    connect();
  }

  void _close() {
    _retry?.cancel();
    _sub?.cancel();
    _sub = null;
    try {
      _ch?.sink.close();
    } catch (_) {}
    _ch = null;
  }

  static String _bare(String a) => a.trim().replaceFirst(RegExp(r'^(https?|wss?)://'), '').replaceAll(RegExp(r'/+$'), '');

  /// Your address first, then the desk's other homes (each once).
  static List<String> _withOthers(String mine, List<String> others) =>
      {_bare(mine), ...others.map(_bare)}.where((a) => a.isNotEmpty).toList();

  List<Uri> homeUris() => [for (final h in _withOthers(home, [defaultHome, ...otherHomes]))
    Uri.parse('ws://${h.contains(':') ? h : '$h:8000'}/ws')];

  List<Uri> remoteUris() => [for (final h in _withOthers(remote, [defaultRemote])) Uri.parse('wss://$h/ws')];

  /// Home network first (quick), then Tailscale; the addresses in each are tried at the same time, and the first
  /// to answer is used. A link only counts once the desk has sent its state.
  ///
  /// Only one search counts at a time: Save and reconnect (or Try again) during a search starts a new one, and the
  /// old one stops when its tries end. It used to carry on: when it ran out of addresses it showed "Can't reach the
  /// desk" over a working link, and kept searching again every few seconds while connected.
  Future<void> connect() async {
    if (_disposed || _ch != null) return;
    final search = ++_search;
    if (_attempt == 0 && link != Link.searching) {
      link = Link.searching;
      notifyListeners();
    }
    for (final (uris, name, wait) in [(homeUris(), 'home network', 3), (remoteUris(), 'Tailscale', 7)]) {
      final tries = [for (final uri in uris) _try(uri, name, Duration(seconds: wait), search)];
      if ((await Future.wait(tries)).contains(true)) return;
      if (search != _search || _disposed) return;
    }
    link = Link.unreachable;
    notifyListeners();
    _attempt++;
    _retry = Timer(Duration(seconds: _attempt < 3 ? 4 : 10), connect);
  }

  /// One address. Several are tried at once: the first to send the desk's state takes the link (and only its
  /// messages are used); the others close.
  Future<bool> _try(Uri uri, String name, Duration wait, int search) async {
    final got = Completer<bool>();
    WebSocketChannel ch;
    try {
      ch = WebSocketChannel.connect(uri);
    } catch (e) {
      lastError = '$e';
      return false;
    }
    // On the web a failed connection also fails `ready`; catch it so it isn't reported as an error.
    ch.ready.then((_) {}, onError: (Object e) {
      lastError = '$e';
      if (!got.isCompleted) got.complete(false);
    });
    final early = <J>[];                 // what arrives before this one has the link
    final sub = ch.stream.listen((raw) {
      final m = jsonDecode(raw as String) as J;
      if (identical(_ch, ch)) {
        _onMessage(m);
        return;
      }
      early.add(m);
      if (m['type'] == 'state' && !got.isCompleted) {
        if (_ch == null && search == _search && !_disposed) {
          _ch = ch;                      // first to answer: this one is the link
          early.forEach(_onMessage);
          got.complete(true);
        } else {
          got.complete(false);           // another address answered first (or a newer search started)
        }
      }
    }, onError: (e) {
      lastError = '$e';
      if (!got.isCompleted) got.complete(false);
    }, onDone: () {
      if (!got.isCompleted) {
        got.complete(false);
      } else if (identical(_ch, ch)) {
        _lost();
      }
    }, cancelOnError: true);
    final ok = await got.future.timeout(wait, onTimeout: () => false);
    if (!ok) {
      if (identical(_ch, ch)) _ch = null;
      sub.cancel();
      try {
        ch.sink.close();
      } catch (_) {}
      return false;
    }
    _sub = sub;
    _attempt = 0;
    via = name;
    link = Link.connected;
    _web = uri.replace(scheme: uri.scheme == 'wss' ? 'https' : 'http', path: '');
    notifyListeners();
    refreshRecordTonight();
    return true;
  }

  void _lost() {
    _ch = null;
    _sub = null;
    link = Link.searching;
    notifyListeners();
    _retry = Timer(const Duration(seconds: 1), connect);
  }

  void _onMessage(J m) {
    if (m['type'] == 'vibe_saved') {
      onVibeSaved?.call(m['vibe'] as String?);
      return;
    }
    if (m['type'] == 'colour_saved') {
      onColourSaved?.call(m['name'] as String? ?? '');
      return;
    }
    if (m['type'] == 'palette_suggested') {
      onPaletteSuggested?.call(m);
      return;
    }
    if (m['type'] == 'colour_deleted') {
      onColourDeleted?.call(m['name'] as String? ?? '', List<String>.from(m['usedIn'] ?? const []));
      return;
    }
    if (m['type'] == 'library') {
      library = m;
      if (m['contract'] is Map) colourContract = ColourContract.fromJson(m['contract'] as Map);
    } else if (m['type'] == 'state') {
      m['palettes'] ??= state['palettes'] ?? []; // regular updates leave the list out (and your colours with it)
      m['myColours'] ??= state['myColours'] ?? [];
      state = m;
    } else {
      return;
    }
    notifyListeners();
  }

  void send(J msg) {
    final ch = _ch;
    if (ch == null) return;
    try {
      ch.sink.add(jsonEncode(msg));
    } catch (_) {}
  }

  // --- reading the state --------------------------------------------------------------------------

  List<J> get lights => List<J>.from(state['lights'] ?? const []);
  List<J> get groups => List<J>.from(state['groups'] ?? const []);
  List<J> get rooms => List<J>.from(state['rooms'] ?? const []);
  List<J> get fixtures => List<J>.from(state['fixtures'] ?? const []);
  List<J> get looks => List<J>.from(state['looks'] ?? const []);
  List<J> get palettes => List<J>.from(state['palettes'] ?? const []);
  J get mode => Map<String, dynamic>.from(state['mode'] ?? const {});
  String? get modeName => mode['name'] as String?;
  J? get running => state['running'] as J?;
  J? get music => state['music'] as J?;
  J get room => Map<String, dynamic>.from(state['room'] ?? const {});
  J get live => Map<String, dynamic>.from(state['live'] ?? const {});
  J get roleSettings => Map<String, dynamic>.from(state['role_settings'] ?? const {});
  int get master => (state['master'] as num? ?? 100).round();
  /// While the look sets each light's level (every look but Music's colours): what the lights are
  /// actually at (level: the room's average, top: the most a drag can reach, label: who set it, lights: each light's
  /// id, name and level). Null otherwise, or on an older desk: the master is the brightness.
  J? get roomLevel {
    final r = state['roomLevel'] as J?;
    return r == null || (r['top'] as num? ?? 0) <= 0 ? null : r;   // (nothing lit to measure: the master's bar)
  }
  /// The room's brightness as the bar shows it: the lights' real level while a look sets it, else the master.
  int get shownLevel => (roomLevel?['level'] as num? ?? master).round();
  /// Is anything lit? Not with the brightness at 0, whatever each light is set to (Home's power button).
  bool get anyLit => master > 0 && lights.any((l) => l['on'] == true);

  /// The house deciding by itself (snapshot["house"]); null on a desk without it.
  J? get house => state['house'] as J?;
  /// Vibes as the desk keeps them (snapshot["vibes"]): each with its dials, patterns and colours; null on an
  /// older desk.
  J? get vibeBook => state['vibes'] as J?;
  List<J> get vibeList => List<J>.from(vibeBook?['list'] ?? const []);
  J? vibe(String id) => vibeList.where((v) => v['id'] == id).firstOrNull;
  bool isMine(String id) => vibe(id)?['mine'] == true;
  J? get hallDimmer => state['hallDimmer'] as J?;

  /// The colour library: yours first, then the desk's by family (each lightest first). Each has name, short
  /// (without the gel number), hex and group.
  List<J> get myColours => List<J>.from((state['myColours'] as List? ?? const []).map((e) => Map<String, dynamic>.from(e as Map)));
  List<J> get allColours => [
        for (final c in myColours) {...c, 'short': c['name'], 'group': 'Yours'},
        ...List<J>.from((library['colours'] as List? ?? const []).map((e) => Map<String, dynamic>.from(e as Map))),
      ];
  List<String> get colourGroups {
    final out = <String>[if (myColours.isNotEmpty) 'Yours'];
    for (final g in List<String>.from(library['groups'] ?? const [])) {
      if (g != 'Yours') out.add(g);
    }
    if (out.length <= (myColours.isNotEmpty ? 1 : 0)) out.add('All colours'); // an older desk: one list
    return out;
  }

  J? houseChoice(String what) => (house?['choices'] as Map?)?[what] as J?;
  List<String> get houseHeld => List<String>.from(house?['held'] ?? const []);

  J settings(String m) => Map<String, dynamic>.from((mode['settings'] ?? const {})[m] ?? const {});

  J? light(String id) => lights.where((l) => l['id'] == id).firstOrNull;
  /// The lights set by hand while a mode runs: his own colour, or his own brightness in the show (the desk's hand_set).
  List<String> get handSet => List<String>.from(mode['held'] ?? const []);

  String lightName(String id) => light(id)?['name'] as String? ?? id;

  List<String> get allIds => List<String>.from(groups.firstOrNull?['lights'] ?? lights.map((l) => l['id']));

  /// Every group: the desk's (after All) and the ones made on this phone.
  List<J> get allGroups => [...groups.skip(1), ...myGroups.map((g) => {...g, 'mine': true})];

  J? fixtureOf(String id) => fixtures.where((f) => (f['bulbs'] as List).contains(id)).firstOrNull;

  List<String> idsIn(Scope s) {
    switch (s.kind) {
      case 'room':
        return List<String>.from(rooms.where((r) => r['name'] == s.id).firstOrNull?['lights'] ?? const []);
      case 'group':
        return List<String>.from(allGroups.where((g) => g['id'] == s.id).firstOrNull?['lights'] ?? const []);
      case 'fixture':
        return List<String>.from(fixtures.where((f) => f['id'] == s.id).firstOrNull?['bulbs'] ?? const []);
      case 'bulb':
        return [s.id];
      default:
        return allIds;
    }
  }

  String scopeName(Scope s) {
    switch (s.kind) {
      case 'room':
        return s.id;
      case 'group':
        return allGroups.where((g) => g['id'] == s.id).firstOrNull?['name'] as String? ?? 'Group';
      case 'fixture':
        return fixtures.where((f) => f['id'] == s.id).firstOrNull?['name'] as String? ?? 'Light';
      case 'bulb':
        return lightName(s.id);
      default:
        return 'All';
    }
  }

  /// Average set level of some lights (off counts as 0).
  int levelOf(List<String> ids) {
    final ls = ids.map(light).whereType<J>().toList();
    if (ls.isEmpty) return 0;
    final sum = ls.fold<num>(0, (a, l) => a + ((l['on'] == true) ? (l['brightness'] as num) : 0));
    return (sum / ls.length).round();
  }

  /// What each light is really showing: [on, level, #rrggbb, (pixels)].
  List? liveOf(String id) {
    final v = live[id];
    if (v is List) return v;
    final l = light(id);
    if (l == null) return null;
    return [l['on'] == true && l['online'] == true, l['brightness'], l['swatch']];
  }

  /// Every palette in every mode, the whites first, each named with its colour temperature (Peter, 7 Nov 2026).
  /// Music runs a white look as it is, with the music on top (the desk's Engine._over_look).
  List<J> paletteOptions(String m) {
    final out = <J>[];
    final whites = (mode['whites'] as Map?)?[m] as List?;
    if (whites != null) {
      for (final w in whites.map((e) => Map<String, dynamic>.from(e as Map))) {
        out.add({
          'id': w['id'],
          'name': w['name'],
          'category': 'Whites',
          'mood': w['about'],
          'kelvin': w['kelvin'],
          'now': w['now'],
          'swatches': w['swatches'],
        });
      }
    } else {
      out.add({
        'id': 'whites',
        'name': (mode['whitesName'] ?? const {})[m] ?? 'Whites',
        'category': 'Whites',
        'mood': 'True whites that follow the time of day',
        'swatches': ['#ffb46b', '#ffd9a8', '#fff1dc', '#ffd9a8'],
      });
    }
    return out..addAll(palettes);
  }

  J? palette(String m, String? id) => paletteOptions(m).where((p) => p['id'] == id).firstOrNull;

  /// A palette's name for a sentence: a white with its colour temperature ("Soft white · 2500 K").
  static String paletteLabel(J? p) =>
      p == null ? '' : p['kelvin'] != null ? '${p['name']} · ${p['kelvin']} K' : p['name'] as String? ?? '';

  /// Most used palettes (Peter, 9 Nov 2026): the desk counts the time each palette is really on the lights,
  /// whoever put it there (lightdesk/usage.py), one list for every mode as the desk keeps one palette for every
  /// mode. The most used first (Follows the sun too), topped up from the list while there's little counted yet.
  ///
  /// The places stay put (Peter, 9 Nov 2026: "I think they should have places and stay there. The highlight it gets
  /// is enough to identify"): the palette that's on is highlighted where it sits, never pulled to the front, and the
  /// order is worked out once, when a screen showing it opens or comes back into view (refreshUsedPalettes), not while
  /// he's looking or because he tapped one, even as the counts move. A palette that's on but not among them (picked
  /// from All palettes) takes the last place, so the others never move; it keeps that place until the next refresh.
  List<J> usedPalettes(String m) {
    final opts = paletteOptions(m);
    J? find(String id) => opts.where((p) => p['id'] == id).firstOrNull;
    var ids = _usedOrder[m];
    if (ids == null || !ids.any((id) => find(id) != null)) {
      ids = _rankUsed(opts);
      if (opts.isNotEmpty) _usedOrder[m] = ids;
    }
    final cur = settings(m)['palette'] as String?;
    if (cur != null && find(cur) != null && !ids.contains(cur)) {
      ids = ids.length < usedShown ? [...ids, cur] : [...ids.take(usedShown - 1), cur];
      _usedOrder[m] = ids;
    }
    return ids.map(find).whereType<J>().toList();
  }

  static const usedShown = 6;
  final Map<String, List<String>> _usedOrder = {};

  /// Work the most used order out again: when a screen with the strip opens or is returned to, or the app comes back.
  /// Never while he's on it. It redraws at once (rebuild), so a screen doesn't reorder a moment after he arrives;
  /// a page opening calls it from initState, where it can't redraw and doesn't need to.
  void refreshUsedPalettes({bool rebuild = true}) {
    _usedOrder.clear();
    if (rebuild) notifyListeners();
  }

  List<String> _rankUsed(List<J> opts) {
    final ids = <String>[];
    bool known(Object? id) => opts.any((p) => p['id'] == id);
    for (final u in state['paletteUse'] as List? ?? const []) {
      final id = u is Map ? u['id'] : null;
      if (ids.length >= usedShown) break;
      if (id is String && known(id) && !ids.contains(id)) ids.add(id);
    }
    for (final p in opts) {
      if (ids.length >= usedShown) break;
      if (p['category'] == 'Whites' && p['id'] != 'whites') continue; // topped up with colour palettes, not every white
      if (!ids.contains(p['id'])) ids.add(p['id'] as String);
    }
    return ids;
  }

  // --- actions ------------------------------------------------------------------------------------

  void setScope(Scope s) {
    scope = s;
    _prefs?.setString('scope', s.encode());
    notifyListeners();
  }

  void setLights(List<String> ids, {bool? on, int? brightness, double? hue, double? sat, int? kelvin}) {
    send({
      'type': 'set',
      'ids': ids,
      'on': ?on,
      'brightness': ?brightness,
      'hue': ?hue,
      'sat': ?sat,
      'kelvin': ?kelvin,
    });
  }

  void setMaster(int v) => send({'type': 'master', 'value': v});
  /// The bar while a look sets its own brightness: the desk moves the master so the room lands on this level.
  void setRoomLevel(int v) => send({'type': 'room_level', 'value': v});

  /// Every light on or off, as the web page's All on / All off.
  void allLights(bool on) => setLights(lights.map((l) => l['id'] as String).toList(), on: on);

  /// All on (Home's power button). With the house on it hands the room back to the house, which decides (and wakes
  /// up to a soft morning white the first time the lights come on in the morning); with it off, the mode again.
  void allOn() => send({'type': 'all_on'});

  /// Reset all: every light back in step with the look, at its level. The mode, palette and master stay.
  void resetAll() => send({'type': 'reset_all'});

  /// Lights set by hand (mode['held']: his own colour, or his own brightness in the show) back to the show, at its
  /// own level: these, or every light. Choosing a mode keeps them as they are; this, Reset all and All on are the ways back.
  void giveBack([List<String>? ids]) => send({'type': 'give_back', 'ids': ?ids});

  void setMode(String m) => send({'type': 'mode_set', 'mode': m});

  void tune(String m, J changes) => send({'type': 'mode_tune', 'mode': m, ...changes});

  void choosePalette(String m, String id) => tune(m, {'palette': id}); // the desk uses it in every mode

  void roleSettingsTune(J changes) => send({'type': 'role_settings', ...changes});

  void stopShow() => send({'type': 'show_stop'});

  /// Shape a vibe on the lights before saving it (settings null: stop and go back to the chosen vibe).
  void vibeTry(String? id, J? settings, {String? from}) =>
      send({'type': 'vibe_try', 'vibe': id, 'settings': settings, 'from': ?from});
  void vibeSave(String? id, J settings, {String? name, String? from}) =>
      send({'type': 'vibe_save', 'vibe': id, 'settings': settings, 'name': ?name, 'from': ?from});
  void vibeReset(String id) => send({'type': 'vibe_reset', 'vibe': id});
  void vibeDelete(String id) => send({'type': 'vibe_delete', 'vibe': id});
  void daySet(J values) => send({'type': 'day_set', ...values});
  void hallSet(J values) => send({'type': 'hall_dimmer', ...values});
  /// Where the house is, for "Follows the sun" (null: back to the desk's guess from its time zone).
  void setPlace(double? lat, double? lon, {String? name}) =>
      send({'type': 'place_set', 'place': lat == null || lon == null ? null : {'lat': lat, 'lon': lon, 'name': ?name}});
  J? get sun => mode['sun'] as J?;
  /// Firelight's burn-down switch (null: a desk from before it). Off, Firelight holds a steady fire; on, it burns down
  /// with the evening as Follows the sun's fire does. The desk glides the room to the new fire.
  bool? get firelightBurn => mode['firelightBurn'] as bool?;
  /// Calls one of the desk's /api pages; null when it can't be reached (the link's own lastError is left alone).
  /// A refusal (not 2xx) always comes back as {'error': ...}, so it can't pass for an answer.
  Future<J?> _api(String path, [J? body]) async {
    final base = _web;
    if (base == null) return null;
    try {
      final u = base.replace(path: path);
      final r = body == null
          ? await http.get(u).timeout(const Duration(seconds: 5))
          : await http.post(u, headers: {'Content-Type': 'application/json'}, body: jsonEncode(body)).timeout(const Duration(seconds: 5));
      final ok = r.statusCode >= 200 && r.statusCode < 300;
      Object? j;
      try {
        j = jsonDecode(r.body);
      } catch (_) {}
      if (ok && j is Map<String, dynamic>) return j;
      final m = j is Map ? j : const {};
      final why = m['error'] ?? m['detail'];
      return {'error': why is String ? why : "The desk refused (HTTP ${r.statusCode})."};
    } catch (_) {
      return null;
    }
  }

  Future<void> refreshRecordTonight() async {
    final st = await _api('/api/record-tonight');
    if (st != null && st['error'] == null && !_disposed) {
      recordTonight = st;
      notifyListeners();
    }
  }

  /// Switches "record tonight" on (until the morning) or off. Returns the desk's reply (with `error` if it refused).
  Future<J?> setRecordTonight(bool on) async {
    final st = await _api('/api/record-tonight', {'on': on});
    if (st != null && st['error'] == null && !_disposed) {
      recordTonight = st;
      notifyListeners();
    }
    return st;
  }

  /// Whether record tonight is on now: the desk's last answer, and its stop time (06:00) not passed since.
  bool get recordingNow {
    final st = recordTonight;
    final until = (st?['until'] as num?)?.toDouble();
    return st?['on'] == true && (until == null || DateTime.now().millisecondsSinceEpoch / 1000 < until);
  }

  /// "That bit was bad": the desk notes the moment beside the night's recordings. Null if it couldn't be reached.
  /// The reply's `recording` says whether there's a recording to go back to; the status is asked again after.
  Future<J?> badBit() async {
    final r = await _api('/api/bad-bit', {'from': 'app'});
    if (r != null) refreshRecordTonight();
    return r;
  }

  void setFirelightBurn(bool on) => send({'type': 'firelight_burn', 'on': on});
  void setRoom(J room) => send({'type': 'room_set', 'room': room});

  void houseAuto(bool on) => send({'type': 'house_auto', 'on': on});
  void houseRelease([String? what]) => send({'type': 'house_release', 'what': ?what});
  void habitForget(String id) => send({'type': 'habit_forget', 'id': id});

  void votePattern(String kind, String key, int vote) => send({'type': 'pattern_vote', 'kind': kind, 'key': key, 'vote': vote});

  void recallLook(String id, {num? fade}) {
    final f = fade ?? fadeOverride;
    send({'type': 'look_recall', 'id': id, 'fade': ?f});
  }

  void setFadeOverride(num? f) {
    fadeOverride = f;
    f == null ? _prefs?.remove('fadeOverride') : _prefs?.setString('fadeOverride', '$f');
    notifyListeners();
  }
  void saveLook(String name, num fade, List<String> ids) => send({'type': 'look_save', 'name': name, 'fade': fade, 'ids': ids});
  void updateLook(String id) => send({'type': 'look_update', 'id': id});
  void editLook(String id, String name, num fade) => send({'type': 'look_edit', 'id': id, 'name': name, 'fade': fade});
  void deleteLook(String id) => send({'type': 'look_delete', 'id': id});
  void moveLook(String id, int delta) => send({'type': 'look_move', 'id': id, 'delta': delta});

  void savePalette(String? id, String name, List<String> colours) =>
      send({'type': 'palette_save', 'id': id, 'name': name, 'colours': colours});
  void deletePalette(String id) => send({'type': 'palette_delete', 'id': id});
  /// Ask the desk to arrange these colours from the colour research (the answer comes to onPaletteSuggested).
  void suggestPaletteOrder(List<String> colours) => send({'type': 'palette_suggest', 'colours': colours});
  void saveColour(String name, List<int> rgb, {String? old}) =>
      send({'type': 'colour_save', 'name': name, 'rgb': rgb, 'old': ?old});
  void deleteColour(String name) => send({'type': 'colour_delete', 'name': name});

  void saveGroup(String? id, String name, List<String> ids) {
    if (id == null) {
      myGroups.add({'id': 'p${DateTime.now().millisecondsSinceEpoch}', 'name': name, 'lights': ids});
    } else {
      final g = myGroups.where((g) => g['id'] == id).firstOrNull;
      if (g != null) {
        g['name'] = name;
        g['lights'] = ids;
      }
    }
    _prefs?.setString('groups', jsonEncode(myGroups));
    notifyListeners();
  }

  void deleteGroup(String id) {
    myGroups.removeWhere((g) => g['id'] == id);
    if (scope.kind == 'group' && scope.id == id) setScope(Scope.all);
    _prefs?.setString('groups', jsonEncode(myGroups));
    notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    _close();
    super.dispose();
  }
}

/// Send at most every [ms] while dragging, and always the final value.
class Throttle {
  final int ms;
  Throttle([this.ms = 50]);
  int _last = 0;
  Timer? _timer;
  VoidCallback? _pending;

  void call(VoidCallback fn) {
    final now = DateTime.now().millisecondsSinceEpoch;
    if (now - _last >= ms) {
      _last = now;
      fn();
      _pending = null;
    } else {
      _pending = fn;
      _timer ??= Timer(Duration(milliseconds: ms - (now - _last)), () {
        _timer = null;
        _last = DateTime.now().millisecondsSinceEpoch;
        _pending?.call();
        _pending = null;
      });
    }
  }
}
