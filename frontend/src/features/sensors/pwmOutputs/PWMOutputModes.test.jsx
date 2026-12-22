import React from 'react';
import { render, screen } from '@testing-library/react';
import { SetPWMOutputModal } from './PWMOutputs';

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
