import { useEffect, useState } from 'react';
import Form from 'react-bootstrap/Form';
import Row from 'react-bootstrap/Row';
import Col from 'react-bootstrap/Col';
import { fetchButtons, setButtonActions } from './api';

const triggers = [
    ['click', 'Click'],
    ['double_click', 'Double click'],
    ['long_press', 'Long press'],
];

export const ButtonSettings = () => {
    const [settings, setSettings] = useState({ buttons: [], actions: [] });
    const [error, setError] = useState(false);

    // Backends without button support don't have the endpoint: show nothing
    useEffect(() => { fetchButtons().then(setSettings).catch(() => {}) }, []);

    const update = async (index, trigger, action) => {
        try {
            setSettings(await setButtonActions({ index, [trigger]: action }));
            setError(false);
        } catch {
            setError(true);
        }
    };

    if (!settings.buttons.length) {
        return null;
    }
    return <Form>
        {settings.buttons.map(button => <Form.Group as={Row} className='mb-3' key={button.index}>
            <Form.Label column lg={2}>Button {button.index + 1}</Form.Label>
            {triggers.map(([trigger, label]) => <Col lg key={trigger}>
                <Form.Label htmlFor={`button-${button.index}-${trigger}`}>{label}</Form.Label>
                <Form.Select id={`button-${button.index}-${trigger}`} value={button[trigger]} onChange={e => update(button.index, trigger, e.target.value)}>
                    {settings.actions.map(action => <option value={action.id} key={action.id}>{action.label}</option>)}
                </Form.Select>
            </Col>)}
        </Form.Group>)}
        {error && <Form.Text className='text-danger'>Could not update the button action.</Form.Text>}
    </Form>
}
