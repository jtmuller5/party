import {NativeModules} from 'react-native';

import type {Project} from '../src/api/types';
import {pinWidget, widgetConnection, widgetProjects} from '../src/widget';

const p = (over: Partial<Project> = {}) => ({id: 'p_a', name: 'A', color: '', icon: null, pinned: false, ...over}) as Project;

test('the widget hears of the server and of a changed list, not of every poll', async () => {
  const native = {connect: jest.fn(), refresh: jest.fn(), pin: jest.fn(async (_: string) => true)};
  NativeModules.PartyWidget = native;
  widgetConnection({url: 'http://x', token: 't', demo: false});
  expect(native.connect).toHaveBeenLastCalledWith('http://x', 't');
  widgetProjects([p()]);
  widgetProjects([p({last_active: 5, busy: true})]);
  expect(native.refresh).toHaveBeenCalledTimes(1);
  widgetProjects([p(), p({id: 'p_b'})]);
  expect(native.refresh).toHaveBeenCalledTimes(2);
  expect(await pinWidget('new')).toBe(true);
  expect(native.pin).toHaveBeenCalledWith('new');
  widgetConnection({url: '', token: '', demo: true});
  expect(native.connect).toHaveBeenLastCalledWith(null, null);
  delete NativeModules.PartyWidget;
  widgetProjects([p()]);
  expect(await pinWidget('projects')).toBe(false);
});
