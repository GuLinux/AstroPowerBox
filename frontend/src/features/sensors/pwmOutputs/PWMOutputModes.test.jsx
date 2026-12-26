import React from 'react';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { configureStore } from '@reduxjs/toolkit';
import { Provider } from 'react-redux';
import { PWMOutputs, SetPWMOutputModal } from './PWMOutputs';

jest.mock('react-redux', () => ({
  ...jest.requireActual('react-redux'),
  useDispatch: () => jest.fn(),
}));

const output = {
  mode: 'off',
  duty: 0,
  max_duty: 1,
  has_temperature: true,
  apply_at_startup: false,
};

test('only offers the automatic modes advertised by the backend', () => {
  render(<SetPWMOutputModal pwmOutput={{...output, supported_modes: ['off', 'fixed', 'target_temperature']}}
    show onClose={() => {}} index={0} />);

  expect(screen.queryByRole('option', {name: 'Set to Temperature'})).not.toBeNull();
  expect(screen.queryByRole('option', {name: 'Set to Dewpoint'})).toBeNull();
});

test('older firmware without capabilities retains its existing automatic modes', () => {
  render(<SetPWMOutputModal pwmOutput={output} show onClose={() => {}} index={0} />);

  expect(screen.queryByRole('option', {name: 'Set to Temperature'})).not.toBeNull();
  expect(screen.queryByRole('option', {name: 'Set to Dewpoint'})).not.toBeNull();
});

test('explains when a saved automatic startup profile was not applied', () => {
  render(<SetPWMOutputModal pwmOutput={{...output, startup_profile_unsupported: true, supported_modes: ['off', 'fixed']}}
    show onClose={() => {}} index={0} />);

  expect(screen.queryByText(/saved automatic startup mode could not be applied/i)).not.toBeNull();
  expect(screen.queryByRole('option', {name: 'Set to Temperature'})).toBeNull();
});

test.each([undefined, null, 0])('defaults an off output with max duty %s to 100%', maxDuty => {
  render(<SetPWMOutputModal pwmOutput={{...output, max_duty: maxDuty}}
    show onClose={() => {}} index={0} />);

  fireEvent.change(screen.getByRole('combobox'), {target: {value: 'fixed'}});
  expect(screen.getByText('100.0%')).not.toBeNull();
  expect(screen.getAllByRole('slider')[0].value).toBe('1');
});

test('preserves the previous maximum duty when an off output is re-enabled', () => {
  render(<SetPWMOutputModal pwmOutput={{...output, max_duty: 0.35}}
    show onClose={() => {}} index={0} />);

  fireEvent.change(screen.getByRole('combobox'), {target: {value: 'fixed'}});
  expect(screen.getByText('35.0%')).not.toBeNull();
  expect(screen.getAllByRole('slider')[0].value).toBe('0.35');
});

test('preserves a zero maximum duty on an already active automatic mode', () => {
  render(<SetPWMOutputModal pwmOutput={{...output, mode: 'target_temperature', max_duty: 0}}
    show onClose={() => {}} index={0} />);

  expect(screen.getByText('0.0%')).not.toBeNull();
  expect(screen.getAllByRole('slider')[0].value).toBe('0');
});

test('reopens the dialog using the latest output settings', () => {
  const initialState = {
    ambient: {dewpoint: null},
    pwmOutputs: {pwmOutputs: [{...output, type: 'output', active: false}], history: []},
  };
  const store = configureStore({
    reducer: (state = initialState, action) => action.type === 'update-output'
      ? {...state, pwmOutputs: {...state.pwmOutputs, pwmOutputs: [action.payload]}}
      : state,
  });
  render(<Provider store={store}><PWMOutputs type="output" /></Provider>);

  fireEvent.click(screen.getByRole('button', {name: 'set'}));
  fireEvent.change(screen.getByRole('combobox'), {target: {value: 'fixed'}});
  expect(screen.getByText('100.0%')).not.toBeNull();
  fireEvent.click(screen.getByText('Close'));
  act(() => store.dispatch({type: 'update-output', payload: {...output, type: 'output', active: false, max_duty: 0.35}}));
  fireEvent.click(screen.getByRole('button', {name: 'set'}));
  fireEvent.change(screen.getByRole('combobox'), {target: {value: 'fixed'}});
  expect(screen.getByText('35.0%')).not.toBeNull();
});
