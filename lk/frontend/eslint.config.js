import js from '@eslint/js'
import hooks from 'eslint-plugin-react-hooks'
import ts from 'typescript-eslint'
import globals from 'globals'

export default ts.config(
  { ignores: ['dist/**', 'coverage/**', 'src/shared/api/schema.d.ts'] },
  js.configs.recommended,
  ...ts.configs.recommended,
  {
    files: ['**/*.{ts,tsx}'],
    languageOptions: { globals: globals.browser },
    plugins: { 'react-hooks': hooks },
    rules: {
      ...hooks.configs.recommended.rules,
      'no-restricted-syntax': [
        'error',
        {
          selector:
            ':matches(JSXIdentifier, Identifier)[name="dangerouslySetInnerHTML"], Literal[value="dangerouslySetInnerHTML"]',
          message: 'Do not insert raw HTML into the page.',
        },
      ],
    },
  },
)
