require 'json'
require 'yaml'
require 'date'

root = File.expand_path(File.dirname(__FILE__))
result = {}
Dir.glob(File.join(root, 'root-screen', '*.json')).each do |path|
  row = JSON.parse(File.read(path))
  files = row.dig('files', 'workflows', 'entries') || []
  workflows = []
  files.each do |file|
    next unless file['type'] == 'blob' && file['name'].match?(/\.ya?ml\z/i)
    text = file.dig('object', 'text')
    item = {'file' => file['name']}
    begin
      normalized = (text || '').sub(/\A\uFEFF/, '')
      data = YAML.safe_load(normalized, permitted_classes: [Date, Time, Symbol], aliases: true)
      if data.is_a?(Hash) && data['jobs'].is_a?(Hash)
        item['has_trigger'] = data.key?('on') || data.key?(true)
        item['workflow_name'] = data['name']
        item['jobs'] = data['jobs'].filter_map do |id, job|
          next unless job.is_a?(Hash)
          {'id' => id, 'name' => job['name'], 'uses' => job['uses'],
           'if' => job['if'], 'runs_on' => job['runs-on'],
           'matrix' => job.dig('strategy', 'matrix'),
           'steps' => (job['steps'].is_a?(Array) ? job['steps'] : []).filter_map do |step|
             next unless step.is_a?(Hash)
             step.select { |key, _| ['name', 'run', 'uses', 'with', 'working-directory', 'if'].include?(key) }
           end}
        end
      else
        item['error'] = 'No workflow jobs mapping'
      end
    rescue => e
      item['error'] = e.class.to_s + ': ' + e.message[0, 180]
    end
    workflows << item
  end
  result[row['repository']['id']] = {'repository' => row['repository']['nameWithOwner'], 'workflows' => workflows}
end
File.write(File.join(root, 'workflows.json'), JSON.pretty_generate(result) + "\n")
puts "Parsed workflows for #{result.size} repositories"
