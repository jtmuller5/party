import React, {useEffect, useState} from 'react';
import {View} from 'react-native';

import {rosterApi, tagsOf, withTags} from '../api/roster';
import {Chip, Field, Note} from '../loops/loop/form';

const OFFERED = 8;

/** What an agent is found by. Its own tags are lit; those your other agents have are a tap away. */
export function TagsField({tags, onChange, typed, onType}: {tags: string[]; onChange: (tags: string[]) => void; /** Not added yet: the page saves it too. */ typed: string; onType: (text: string) => void}) {
  const [used, setUsed] = useState<string[]>([]);
  useEffect(() => {
    rosterApi
      .list()
      .then(all => setUsed(tagsOf(all)))
      .catch(() => {});
  }, []);
  const add = (text: string) => {
    onChange(withTags(tags, text));
    onType('');
  };
  const others = used.filter(x => !tags.some(y => y.toLowerCase() === x.toLowerCase())).slice(0, OFFERED);
  return (
    <View>
      {tags.length + others.length > 0 && (
        <View style={{flexDirection: 'row', flexWrap: 'wrap'}}>
          {tags.map(x => (
            <Chip key={x} label={x} on onPress={() => onChange(tags.filter(y => y !== x))} />
          ))}
          {others.map(x => (
            <Chip key={x} label={x} on={false} onPress={() => onChange([...tags, x])} />
          ))}
        </View>
      )}
      <Field
        accessibilityLabel="Add a tag"
        value={typed}
        onChangeText={text => (text.includes(',') ? add(text) : onType(text))}
        onSubmitEditing={() => add(typed)}
        submitBehavior="submit"
        returnKeyType="done"
        maxLength={25}
        autoCapitalize="none"
        placeholder="React Native, testing"
      />
      <Note text="A specialty or a stack, to find it by. Commas between them. The coordinator sees them too." />
    </View>
  );
}
