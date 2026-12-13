import React, {useState, type ReactNode} from 'react';

interface ButtonProps {
  label: string;
  onClick?: () => void;
  children?: ReactNode;
}

export function Button({label, onClick, children}: ButtonProps) {
  return (
    <button type="button" className="btn btn-primary" onClick={onClick} aria-label={label} data-test-id="button" disabled>
      {children ?? label}
    </button>
  );
}

const identity = <T,>(value: T): T => value;
const constrained = <T extends object>(value: T) => value;

export const List = <T extends {id: string}>({items, render}: {items: T[]; render: (item: T) => ReactNode}) => (
  <ul>
    {items.map((item) => (
      <li key={item.id}>{render(item)}</li>
    ))}
  </ul>
);

export default function App(): JSX.Element {
  const [count, setCount] = useState<number>(0);
  const props = {label: 'Spread', title: "C:\path"};
  const element = <Button {...props} />;
  const message = count > 1 ? <em>many</em> : <strong>one</strong>;
  return (
    <>
      <h1 title="It's a title: \n stays raw">Counter: {count} item{count === 1 ? '' : 's'}</h1>
      {/* a comment child */}
      {}
      <svg:rect xlink:href="#a" width={10} />
      <React.Fragment key="fragment">
        Text with apostrophe's and "quotes" &amp; entities &gt; less
        {element}
        {message}
      </React.Fragment>
      <Button label="Increment" onClick={() => setCount((value) => value + 1)}>
        <span>{`count is ${count}`}</span>
      </Button>
      {count > 3 && <p>Large: {count / 2}</p>}
      <input value={count} onChange={(event) => setCount(Number(event.target.value))} />
      <List<{id: string}> items={[]} render={(item) => <b>{item.id}</b>} />
    </>
  );
}
