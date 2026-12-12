// The app's side of more colours, colours of your own, the white looks and the music meter (no desk needed).
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lightdesk_remote/colours.dart';
import 'package:lightdesk_remote/desk.dart';
import 'package:lightdesk_remote/mode.dart' show listeningText;
import 'package:lightdesk_remote/palettes.dart' show shortColour, suggestName;

Desk deskWith(Map<String, dynamic> state, {Map<String, dynamic>? library}) {
  final d = Desk();
  d.state = state;
  if (library != null) d.library = library;
  return d;
}

void main() {
  setUpAll(() {
    colourContract = ColourContract.fromJson(jsonDecode(File('test/colour_contract.json').readAsStringSync()) as Map);
  });

  test('whites are each named with their kelvin, and offered in Music too', () {
    // The desk sends its white looks for every mode (Desk state "whites"); "Through the day" is folded into Follows
    // the sun (Peter, 11 Dec 2026), so Follows the sun is the one white looks are topped up with.
    final whites = [
      {'id': 'white-soft', 'name': 'Soft white', 'kelvin': 2500, 'about': 'Soft', 'swatches': ['#ffa257']},
      {'id': 'white-sun', 'name': 'Follows the sun', 'kelvin': null, 'now': 4800, 'about': 'Sun', 'swatches': ['#fff']},
    ];
    final d = deskWith({
      'mode': {
        'whites': {'living': whites, 'music': whites},
      },
      'palettes': [
        {'id': 'turrell', 'name': 'Turrell', 'category': 'Light and colour', 'swatches': ['#d72f92']},
        {'id': 'kusama', 'name': 'Kusama', 'category': 'Light and colour', 'swatches': ['#e03030']},
      ],
    });
    final names = d.paletteOptions('living').map(Desk.paletteLabel).toList();
    expect(names, ['Soft white · 2500 K', 'Follows the sun', 'Turrell', 'Kusama']);
    expect(d.palette('living', 'white-sun')?['now'], 4800);
    // Most used palettes are topped up with colour palettes, not every white.
    expect(d.usedPalettes('living').map((p) => p['id']), ['white-sun', 'turrell', 'kusama']);
    // Most used (Peter, 9 Nov 2026): what the desk counted most on the lights, whites too, then topped up. Worked out
    // again when a screen opens (refreshUsedPalettes).
    d.refreshUsedPalettes();
    d.state['paletteUse'] = [
      {'id': 'turrell', 'minutes': 300},
      {'id': 'gone', 'minutes': 200},
      {'id': 'white-sun', 'minutes': 40},
    ];
    expect(d.usedPalettes('living').map((p) => p['id']), ['turrell', 'white-sun', 'kusama']);
    // Every palette in every mode (Peter, 7 Nov 2026): Music offers the white looks too.
    expect(d.paletteOptions('music').map((p) => p['id']), ['white-soft', 'white-sun', 'turrell', 'kusama']);
    expect(d.palette('living', 'white-soft')?['category'], 'Whites');
  });

  test('most used palettes keep their places (Peter, 9 Nov 2026)', () {
    final d = deskWith({
      'mode': {
        'whites': {
          'living': [
            {'id': 'white-soft', 'name': 'Soft white', 'kelvin': 2500, 'swatches': ['#ffa257']},
            {'id': 'white-sun', 'name': 'Follows the sun', 'kelvin': null, 'swatches': ['#fff']},
          ],
        },
        'settings': {'living': {'palette': 'p5'}},
      },
      'palettes': [
        for (var i = 1; i <= 9; i++) {'id': 'p$i', 'name': 'P$i', 'category': 'Light and colour', 'swatches': ['#d72f92']},
      ],
      'paletteUse': [
        for (final id in ['white-sun', 'p1', 'p2', 'p3', 'p4', 'p5', 'p6']) {'id': id, 'minutes': 10},
      ],
    });
    ids() => d.usedPalettes('living').map((p) => p['id']).toList();
    void on(String id) => d.state['mode']['settings']['living']['palette'] = id;
    const order = ['white-sun', 'p1', 'p2', 'p3', 'p4', 'p5'];
    // The one that's on stays where it sits (highlighted there), not pulled to the front.
    expect(ids(), order);
    // Tapping another, or the counts moving while he looks, doesn't reshuffle.
    on('p2');
    d.state['paletteUse'] = [
      for (final id in ['p2', 'p6', 'white-sun', 'p1']) {'id': id, 'minutes': 10},
    ];
    expect(ids(), order);
    // One that's on but not among them (from All palettes) takes the last place; the rest don't move.
    on('p9');
    expect(ids(), ['white-sun', 'p1', 'p2', 'p3', 'p4', 'p9']);
    // ... and keeps it after he taps back to one in the list.
    on('p1');
    expect(ids(), ['white-sun', 'p1', 'p2', 'p3', 'p4', 'p9']);
    // Opening the screen again works the order out afresh, topped up with colour palettes (Soft white isn't one).
    d.refreshUsedPalettes();
    expect(ids(), ['p2', 'p6', 'white-sun', 'p1', 'p3', 'p4']);
  });

  test('a mode the desk sends no whites for offers just its palettes, with no made-up white', () {
    // The app's old stand-in white ("whites", named from whitesName) is retired with Through the day (11 Dec 2026).
    final d = deskWith({
      'mode': {'whitesName': {'living': 'Daylight'}},
      'palettes': [
        {'id': 'turrell', 'name': 'Turrell', 'category': 'Light and colour', 'swatches': ['#d72f92']},
      ],
    });
    expect(d.paletteOptions('living').map((p) => p['id']), ['turrell']);
  });

  test('your colours come first, then the library by family', () {
    final d = deskWith({
      'myColours': [
        {'name': 'Sofa glow', 'hex': '#fa785a', 'group': 'Yours', 'mine': true, 'usedIn': []},
      ],
    }, library: {
      'colours': [
        {'name': 'Candle', 'short': 'Candle', 'hex': '#ff9329', 'group': 'Whites'},
        {'name': 'Scarlet (L024)', 'short': 'Scarlet', 'hex': '#ff1e3c', 'group': 'Reds'},
      ],
      'groups': ['Yours', 'Whites', 'Reds'],
    });
    expect(d.allColours.map((c) => c['name']), ['Sofa glow', 'Candle', 'Scarlet (L024)']);
    expect(d.allColours.first['group'], 'Yours');
    expect(d.colourGroups, ['Yours', 'Whites', 'Reds']);
  });

  test('without colours of your own, no Yours family; an older desk shows one list', () {
    expect(deskWith({}, library: {'colours': [], 'groups': ['Yours', 'Reds']}).colourGroups, ['Reds']);
    expect(deskWith({}, library: {'colours': [{'name': 'Gold', 'hex': '#ffbe28'}]}).colourGroups, ['All colours']);
  });


  test('gel numbers stay off the chips', () {
    expect(shortColour('Congo Blue (L181)'), 'Congo Blue');
    expect(shortColour('Wine'), 'Wine');
  });

  test('a colour you make gets a name from its hue, deep when dark', () {
    expect(suggestName(const HSVColor.fromAHSV(1, 0, 1, 1)), 'Red');
    expect(suggestName(const HSVColor.fromAHSV(1, 0, 1, 0.3)), 'Deep red');
    expect(suggestName(const HSVColor.fromAHSV(1, 0, 0, 0.3)), 'Dim white');
  });

  test('the music meter says whether the level is right', () {
    expect(listeningText({'source': 'line in', 'silent': false, 'peak': -12, 'clipping': false}), 'Hearing line in · level good.');
    expect(listeningText({'source': 'line in', 'silent': false, 'peak': -40, 'clipping': false}), contains('level low'));
    expect(listeningText({'source': 'line in', 'silent': false, 'peak': -1, 'clipping': true}), contains('too high'));
    expect(listeningText({'source': 'line in', 'silent': true}), 'Listening (line in): no music right now.');
    expect(listeningText({'source': 'no input', 'silent': true}), 'Listening: line input unplugged.');
  });

  test('colour names and controls come from the desk', () {
    // colour_contract.json is the desk's contract (tests/test_colours_whites.py checks it still matches).
    expect(colourContract.whitePresets.map((w) => w[0]), ['Candle', 'Soft white', 'Warm white', 'Neutral white', 'Cool white', 'Daylight']);
    expect(colourContract.whitePresets.map((w) => w[1]), [2200, 2500, 2700, 4000, 5000, 6500]);
    expect([colourContract.whiteMin, colourContract.whiteMax, colourContract.whiteDefault], [2200, 6500, 2700]);
    expect(whiteName(2700), 'Warm white');
    expect(hueName(225, 100), 'Blue');
    expect(hueName(225, 20), 'Pale blue');
    expect(hueName(0, 5), 'White');
    // Before the desk has sent it, nothing is named (there's nothing to show yet).
    final sent = colourContract;
    colourContract = const ColourContract();
    expect(whiteName(2700), '');
    colourContract = sent;
  });
}
